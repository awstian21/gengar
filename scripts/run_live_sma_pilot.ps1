[CmdletBinding()]
param(
    [ValidateRange(5, 300)]
    [int]$RestartDelaySeconds = 15
)

$ErrorActionPreference = 'Stop'

# Keep exactly one supervisor alive. Its child is the only process allowed to
# run the bounded live SMA BTC pilot from this launcher.
$mutex = [System.Threading.Mutex]::new($false, 'Global\GengarAutoBtcSmaPilot')
if (-not $mutex.WaitOne(0, $false)) {
    throw 'AutoBTC SMA live supervisor is already running.'
}

try {
    $root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $python = Join-Path $root '.venv-local311\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        throw "Local Python runtime not found: $python"
    }

    $logDir = Join-Path $root 'logs'
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $engineLog = Join-Path $logDir 'autobtc_live_sma.stdout.log'
    $supervisorLog = Join-Path $logDir 'autobtc_live_sma_supervisor.log'

    # Deliberately scoped live configuration. Do not broaden this launcher to
    # candidates, Kelly sizing, ETH, or other AutoBTC signals.
    $env:LIVE_PILOT = 'true'
    $env:LIVE_AUTOBTC_SMA_PILOT = 'true'
    $env:LIVE_AUTOBTC_CANDIDATES = 'false'
    $env:LIVE_AUTOBTC_KELLY = 'false'
    $env:AUTO_BTC_ONLY = 'true'
    $env:DRY_RUN = 'false'
    $env:PYTHONUNBUFFERED = '1'

    while ($true) {
        $started = (Get-Date).ToUniversalTime().ToString('o')
        Add-Content -LiteralPath $supervisorLog -Value "$started START engine.live_pilot"
        Push-Location $root
        try {
            & $python -u -m engine.live_pilot *>> $engineLog
            $exitCode = $LASTEXITCODE
        }
        finally {
            Pop-Location
        }

        $stopped = (Get-Date).ToUniversalTime().ToString('o')
        Add-Content -LiteralPath $supervisorLog -Value "$stopped EXIT code=$exitCode; retry_in=${RestartDelaySeconds}s"
        Start-Sleep -Seconds $RestartDelaySeconds
    }
}
finally {
    $mutex.ReleaseMutex() | Out-Null
    $mutex.Dispose()
}
