param(
    [Parameter(Mandatory = $true)][string]$Sdk,
    [Parameter(Mandatory = $true)][string]$Tools,
    [Parameter(Mandatory = $true)][string]$Output
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
Push-Location $root
try {
    $version = & uv run --locked python deploy/release/version.py
    if ($LASTEXITCODE -ne 0) { throw 'Application version check failed' }
    $revision = & git rev-parse HEAD
    if ($LASTEXITCODE -ne 0) { throw 'Could not resolve application commit' }
    New-Item -ItemType Directory -Force $Output | Out-Null
    $argsCommon = @{
        MediaSdk = Join-Path $Sdk 'media'
        MetadataSdk = Join-Path $Sdk 'metadata'
        PythonZip = Join-Path $Tools 'python-embed.zip'
        FfmpegDir = Join-Path $Tools 'ffmpeg/bin'
        ExifToolDir = Join-Path $Tools 'exiftool'
        ToolNotices = Join-Path $Tools 'tool-notices'
        BuildRevision = $revision
        BridgeBuildDirectory = Join-Path $Output 'bridge-build'
    }
    foreach ($kind in @('worker', 'server')) {
        $path = Join-Path $Output "360-export-${kind}-$version-win-x64.zip"
        & ./deploy/build-windows-package.ps1 @argsCommon -OutputZip $path -Standalone:($kind -eq 'server')
        & uv run --locked python deploy/release/windows_smoke.py $path $kind $version $revision
        if ($LASTEXITCODE -ne 0) { throw "Extracted $kind package failed validation" }
        Write-Output ("Verified " + (Split-Path -Leaf $path) + " at " + (Get-Item -LiteralPath $path).Length + " bytes")
    }
} finally {
    Pop-Location
}
