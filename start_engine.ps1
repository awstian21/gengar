# FIX 6 (2026-04-17): only kill the engine specifically — NOT all python processes.
# Previous version killed LSE Sniper, Motor C, and any other Python bot running.
# Now uses: 1) engine.pid lookup; 2) fallback to command-line match "engine.main"

# Method 1: kill by engine.pid file (preferred, precise)
$enginePidFile = 'D:\claude\polybot\logs\engine.pid'
if (Test-Path $enginePidFile) {
    $pidStr = (Get-Content $enginePidFile -ErrorAction SilentlyContinue).Trim()
    if ($pidStr -match '^\d+$') {
        Stop-Process -Id ([int]$pidStr) -Force -ErrorAction SilentlyContinue
    }
}

# Method 2: fallback — match python processes running "engine.main" specifically
# (Uses WMI CommandLine to filter; leaves other python scripts alone)
Get-WmiObject Win32_Process -Filter 'Name="python.exe"' -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -match 'engine\.main'
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}

Start-Sleep -Seconds 2
Remove-Item $enginePidFile -Force -ErrorAction SilentlyContinue
Set-Content 'D:\claude\polybot\logs\engine.log' ''
Set-Content 'D:\claude\polybot\logs\engine_stderr.log' ''
$p = Start-Process -FilePath 'C:\Users\W10\AppData\Local\Programs\Python\Python314\python.exe' -ArgumentList '-u','-m','engine.main' -WorkingDirectory 'D:\claude\polybot' -RedirectStandardOutput 'D:\claude\polybot\logs\engine.log' -RedirectStandardError 'D:\claude\polybot\logs\engine_stderr.log' -WindowStyle Hidden -PassThru
# NOTE: don't write engine.pid here — the engine writes its own pid internally on startup.
# Writing it from ps1 BEFORE engine boots causes the engine's self-check to abort.
Write-Host "PID: $($p.Id)"
