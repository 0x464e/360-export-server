param(
    [Parameter(Mandatory = $true)][string]$Controller,
    [Parameter(Mandatory = $true)][string]$WorkerId,
    [string]$Mappings,
    [string]$Scratch = (Join-Path $env:LOCALAPPDATA 'Insta360StitchServer\scratch'),
    [string]$SdkHelper,
    [string]$SdkModels
)

$ErrorActionPreference = 'Stop'
if ($SdkHelper) { $env:STITCH_SDK_HELPER = (Resolve-Path -LiteralPath $SdkHelper).Path }
if ($SdkModels) { $env:STITCH_SDK_MODELS = (Resolve-Path -LiteralPath $SdkModels).Path }
$workerArgs = @('run', '--locked', '--no-dev', 'python', '-m', 'stitch_server', 'worker',
    '--controller', $Controller, '--id', $WorkerId, '--scratch', $Scratch)
if ($Mappings) { $workerArgs += @('--mappings', (Resolve-Path -LiteralPath $Mappings).Path) }
$exitCode = 1
$readToken = -not $env:STITCH_WORKER_TOKEN
if ($readToken) {
    $secret = Read-Host 'Worker token' -AsSecureString
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    try { $env:STITCH_WORKER_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
}

Push-Location (Join-Path $PSScriptRoot '..')
try {
    & uv @workerArgs
    $exitCode = $LASTEXITCODE
} finally {
    Pop-Location
    if ($readToken) { Remove-Item Env:STITCH_WORKER_TOKEN -ErrorAction SilentlyContinue }
}
exit $exitCode
