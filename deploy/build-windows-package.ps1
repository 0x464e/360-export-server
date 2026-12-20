param(
    [Parameter(Mandatory = $true)][string]$MediaSdk,
    [Parameter(Mandatory = $true)][string]$MetadataSdk,
    [Parameter(Mandatory = $true)][string]$PythonZip,
    [Parameter(Mandatory = $true)][string]$FfmpegDir,
    [Parameter(Mandatory = $true)][string]$ExifToolDir,
    [Parameter(Mandatory = $true)][string]$ToolNotices,
    [Parameter(Mandatory = $true)][string]$OutputZip,
    [switch]$Standalone,
    [string]$BuildRevision,
    [string]$BridgeBuildDirectory
)

$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitProcess) { throw 'Use an x64 Visual Studio developer shell.' }
$cmake = Get-Command cmake.exe -ErrorAction SilentlyContinue
if (-not $cmake) { throw 'Open an x64 Visual Studio developer shell with CMake available.' }

$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$media = (Resolve-Path -LiteralPath $MediaSdk).Path
$metadata = (Resolve-Path -LiteralPath $MetadataSdk).Path
$pythonArchive = (Resolve-Path -LiteralPath $PythonZip).Path
$ffmpeg = (Resolve-Path -LiteralPath $FfmpegDir).Path
$exif = (Resolve-Path -LiteralPath $ExifToolDir).Path
$notices = (Resolve-Path -LiteralPath $ToolNotices).Path
$destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputZip)
if ([IO.Path]::GetExtension($destination) -ne '.zip') { throw 'OutputZip must end with .zip.' }
if (Test-Path -LiteralPath $destination) { throw "Output ZIP already exists: $destination" }
$null = Get-Command uv.exe
if ($Standalone) { $null = Get-Command npm.cmd }

$mediaBin = Join-Path $media 'bin'
$models = Join-Path $mediaBin 'models'
$metadataDll = Join-Path $metadata 'bin\InsMetaDataSDK.dll'
$exifExe = Join-Path $exif 'exiftool.exe'
if (-not (Test-Path -LiteralPath $exifExe)) { $exifExe = Join-Path $exif 'exiftool(-k).exe' }
foreach ($path in @((Join-Path $mediaBin 'MediaSDK.dll'), $metadataDll,
                   (Join-Path $ffmpeg 'ffmpeg.exe'), (Join-Path $ffmpeg 'ffprobe.exe'), $exifExe)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing packaging input: $path" }
}
if (-not (Test-Path -LiteralPath $models -PathType Container)) { throw 'Missing SDK models directory.' }
if (-not (Get-ChildItem -LiteralPath $notices -File -Recurse | Select-Object -First 1)) {
    throw 'Supply the FFmpeg and ExifTool license and source notices.'
}

$workspace = Join-Path ([IO.Path]::GetTempPath()) ("export360-package-" + [Guid]::NewGuid().ToString('N'))
$bundleName = if ($Standalone) { '360-export-server' } else { '360-export-worker' }
$bundle = Join-Path $workspace $bundleName
$python = Join-Path $bundle 'python'
$tools = Join-Path $bundle 'tools'
$sdk = Join-Path $bundle 'sdk'
$packages = Join-Path $bundle 'app\packages'
$source = Join-Path $bundle 'app\export_server'
$zipTemp = "$destination.$([Guid]::NewGuid().ToString('N')).tmp"
Push-Location $root
try {
    New-Item -ItemType Directory -Force $python, $tools, $sdk, $packages, $source | Out-Null
    Expand-Archive -LiteralPath $pythonArchive -DestinationPath $python
    $pth = @(Get-ChildItem -LiteralPath $python -Filter 'python*._pth' -File)
    if ($pth.Count -ne 1 -or -not (Test-Path -LiteralPath (Join-Path $python 'LICENSE.txt'))) {
        throw 'Use the official Windows x64 Python embeddable distribution.'
    }
    # The embedded Python path is relocatable and excludes the desktop's installed Python packages.
    $stdlibZip = [IO.Path]::ChangeExtension($pth[0].Name, '.zip')
    Set-Content -LiteralPath $pth[0].FullName -Encoding ASCII -Value @($stdlibZip, '.', '..\app', '..\app\packages')
    $pythonExe = Join-Path $python 'python.exe'
    & $pythonExe -c "import struct,sys; sys.exit(not (sys.platform == 'win32' and struct.calcsize('P') == 8 and sys.version_info >= (3,12)))"
    if ($LASTEXITCODE -ne 0) { throw 'Use Python 3.12 or later for Windows x64.' }

    $requirements = Join-Path $workspace 'requirements.txt'
    & uv export --locked --no-dev --no-emit-project --output-file $requirements
    if ($LASTEXITCODE -ne 0) { throw 'Could not export locked dependencies.' }
    & uv pip install --python $pythonExe --target $packages --only-binary=:all: --require-hashes --no-deps -r $requirements
    if ($LASTEXITCODE -ne 0) { throw 'Could not install locked worker dependencies into the ZIP.' }
    Copy-Item -Path (Join-Path $root 'export_server\*.py') -Destination $source

    Copy-Item -LiteralPath (Join-Path $ffmpeg 'ffmpeg.exe'), (Join-Path $ffmpeg 'ffprobe.exe') -Destination $tools
    Get-ChildItem -LiteralPath $ffmpeg -File -Filter '*.dll' | Copy-Item -Destination $tools
    Copy-Item -LiteralPath $exifExe -Destination (Join-Path $tools 'exiftool.exe')
    $exifFiles = Join-Path $exif 'exiftool_files'
    if (Test-Path -LiteralPath $exifFiles -PathType Container) {
        Copy-Item -LiteralPath $exifFiles -Destination $tools -Recurse
    }
    Copy-Item -LiteralPath $notices -Destination (Join-Path $bundle 'tool-notices') -Recurse

    $bridgeBuild = if ($BridgeBuildDirectory) { $BridgeBuildDirectory } else { Join-Path $workspace 'bridge' }
    & $cmake.Source -S (Join-Path $root 'native') -B $bridgeBuild -A x64 "-DMEDIA_SDK_ROOT=$media" "-DMETADATA_SDK_ROOT=$metadata" | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'SDK bridge configuration failed.' }
    & $cmake.Source --build $bridgeBuild --config Release | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'SDK bridge build failed.' }
    $bridge = Join-Path $bridgeBuild 'Release\stitch-sdk-bridge.exe'
    # Preserve the SDK's app-local DLL layout. Keep these DLLs away from Python and the media tools.
    Get-ChildItem -LiteralPath $mediaBin -File -Filter '*.dll' |
        Where-Object { $_.Name -notin @('CameraSDK.dll', 'InsMetaDataSDK.dll') } | Copy-Item -Destination $sdk
    Copy-Item -LiteralPath $metadataDll, $bridge -Destination $sdk
    Copy-Item -LiteralPath $models -Destination $sdk -Recurse
    Copy-Item -LiteralPath (Join-Path $root 'LICENSE'), (Join-Path $root 'THIRD_PARTY_NOTICES.md') -Destination $bundle
    foreach ($sdkInput in @(@{Name = 'media'; Path = $media}, @{Name = 'metadata'; Path = $metadata})) {
        $sdkNotices = @(Get-ChildItem -LiteralPath $sdkInput.Path -File |
            Where-Object { $_.Name -match '^(LICENSE|COPYING|NOTICE|README|EULA|THIRD-PARTY)' })
        if ($sdkNotices.Count) {
            $noticeDir = Join-Path $bundle ("sdk-notices\" + $sdkInput.Name)
            New-Item -ItemType Directory -Force $noticeDir | Out-Null
            $sdkNotices | Copy-Item -Destination $noticeDir
        }
    }
    if ($BuildRevision) {
        $version = & $pythonExe (Join-Path $PSScriptRoot 'release\version.py') $root
        if ($LASTEXITCODE -ne 0) { throw 'Application version check failed.' }
        @{version = $version; revision = $BuildRevision} | ConvertTo-Json -Compress |
            Set-Content -Encoding ASCII -LiteralPath (Join-Path $bundle 'BUILD-INFO.json')
    }

    $module = 'export_server.windows_worker'
    if ($Standalone) {
        $webRoot = Join-Path $root 'web'
        & npm.cmd --prefix $webRoot ci
        if ($LASTEXITCODE -ne 0) { throw 'Could not install the locked web dependencies.' }
        & npm.cmd --prefix $webRoot run build
        if ($LASTEXITCODE -ne 0) { throw 'Could not build the web interface.' }
        Copy-Item -LiteralPath (Join-Path $webRoot 'dist') -Destination (Join-Path $bundle 'app\web') -Recurse
        $migrations = Join-Path $source 'migrations'
        New-Item -ItemType Directory $migrations | Out-Null
        Copy-Item -Path (Join-Path $root 'export_server\migrations\*.sql') -Destination $migrations
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Start 360-export-server.cmd') -Destination $bundle
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'windows-controller.md') -Destination (Join-Path $bundle 'README.md')
        $module = 'export_server.windows_controller'
    } else {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Start worker.cmd'),
            (Join-Path $PSScriptRoot 'Configure worker.cmd') -Destination $bundle
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'windows-worker.md') -Destination (Join-Path $bundle 'README.md')
    }

    & $pythonExe -m $module --diagnostics
    if ($LASTEXITCODE -ne 0) { throw 'The Windows package failed diagnostics.' }
    & (Join-Path $tools 'ffprobe.exe') -version | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'The bundled FFprobe failed to start.' }
    & (Join-Path $tools 'ffmpeg.exe') -version | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'The bundled FFmpeg failed to start.' }
    & (Join-Path $tools 'exiftool.exe') -ver | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'The bundled ExifTool failed to start.' }

    New-Item -ItemType Directory -Force ([IO.Path]::GetDirectoryName($destination)) | Out-Null
    Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::Open($zipTemp, [IO.Compression.ZipArchiveMode]::Create)
    try {
        Get-ChildItem -LiteralPath $bundle -File -Recurse -Force | ForEach-Object {
            $entry = $_.FullName.Substring($workspace.Length + 1).Replace('\', '/')
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                $archive, $_.FullName, $entry, [IO.Compression.CompressionLevel]::Optimal)
        }
    } finally {
        $archive.Dispose()
    }
    [IO.File]::Move($zipTemp, $destination)
    Write-Output $destination
} finally {
    Pop-Location
    if (Test-Path -LiteralPath $zipTemp) { Remove-Item -LiteralPath $zipTemp -Force }
    if (Test-Path -LiteralPath $workspace) { Remove-Item -LiteralPath $workspace -Force -Recurse }
}
