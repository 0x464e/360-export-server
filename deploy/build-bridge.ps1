param(
    [Parameter(Mandatory = $true)][string]$MediaSdk,
    [Parameter(Mandatory = $true)][string]$MetadataSdk,
    [string]$BuildDir = (Join-Path $env:LOCALAPPDATA 'Insta360StitchServer\bridge-build')
)

$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitProcess) { throw 'Use an x64 Visual Studio developer shell.' }
$cmake = Get-Command cmake.exe -ErrorAction SilentlyContinue
if (-not $cmake) { throw 'Open an x64 Visual Studio developer shell with CMake available.' }

$media = (Resolve-Path -LiteralPath $MediaSdk).Path
$metadata = (Resolve-Path -LiteralPath $MetadataSdk).Path
$bin = Join-Path $media 'bin'
$metadataDll = Join-Path $metadata 'bin\InsMetaDataSDK.dll'
foreach ($file in @((Join-Path $bin 'MediaSDK.dll'), $metadataDll)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing SDK runtime file: $file" }
}

& $cmake.Source -S (Join-Path $PSScriptRoot '..\native') -B $BuildDir -A x64 "-DMEDIA_SDK_ROOT=$media" "-DMETADATA_SDK_ROOT=$metadata"
if ($LASTEXITCODE -ne 0) { throw 'SDK bridge configuration failed.' }
& $cmake.Source --build $BuildDir --config Release
if ($LASTEXITCODE -ne 0) { throw 'SDK bridge build failed.' }

$runtimeDll = Join-Path $bin 'InsMetaDataSDK.dll'
if (-not (Test-Path -LiteralPath $runtimeDll -PathType Leaf) -or
    (Get-FileHash -LiteralPath $runtimeDll).Hash -ne (Get-FileHash -LiteralPath $metadataDll).Hash) {
    Copy-Item -LiteralPath $metadataDll -Destination $runtimeDll -Force
}
$helper = Join-Path $bin 'stitch-sdk-bridge.exe'
Copy-Item -LiteralPath (Join-Path $BuildDir 'Release\stitch-sdk-bridge.exe') -Destination $helper -Force
$versionFile = [IO.Path]::GetTempFileName()
try {
    & $helper 'v1' 'version' $versionFile
    if ($LASTEXITCODE -ne 0) { throw 'The bridge could not load Media SDK 3.2.0.' }
    $version = Get-Content -Raw -LiteralPath $versionFile | ConvertFrom-Json
    if ($version.protocol -ne 1 -or $version.sdk -ne '3.2.0') { throw 'Unexpected SDK bridge version.' }
    Write-Output $helper
} finally {
    Remove-Item -LiteralPath $versionFile
}
