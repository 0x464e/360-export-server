param(
    [Parameter(Mandatory = $true)][string]$MediaSdk,
    [Parameter(Mandatory = $true)][string]$MetadataSdk,
    [Parameter(Mandatory = $true)][string]$BuildDir
)

$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitProcess) { throw 'Use an x64 Visual Studio developer shell.' }
$cmake = Get-Command cmake.exe -ErrorAction SilentlyContinue
if (-not $cmake) { throw 'Open an x64 Visual Studio developer shell with CMake available.' }

$media = (Resolve-Path -LiteralPath $MediaSdk).Path
$metadata = (Resolve-Path -LiteralPath $MetadataSdk).Path
& $cmake.Source -S (Join-Path $PSScriptRoot '..\native') -B $BuildDir -A x64 "-DMEDIA_SDK_ROOT=$media" "-DMETADATA_SDK_ROOT=$metadata" | Out-Host
if ($LASTEXITCODE -ne 0) { throw 'SDK bridge configuration failed.' }
& $cmake.Source --build $BuildDir --config Release | Out-Host
if ($LASTEXITCODE -ne 0) { throw 'SDK bridge build failed.' }
(Resolve-Path -LiteralPath (Join-Path $BuildDir 'Release\stitch-sdk-bridge.exe')).Path
