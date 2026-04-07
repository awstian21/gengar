Get-Process python -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Remove-Item 'D:\claude\polybot\logs\engine.pid' -Force -ErrorAction SilentlyContinue
Set-Content 'D:\claude\polybot\logs\engine.log' ''
Set-Content 'D:\claude\polybot\logs\engine_stderr.log' ''
$p = Start-Process -FilePath 'C:\Users\W10\AppData\Local\Programs\Python\Python314\python.exe' -ArgumentList '-u','-m','engine.main' -WorkingDirectory 'D:\claude\polybot' -RedirectStandardOutput 'D:\claude\polybot\logs\engine.log' -RedirectStandardError 'D:\claude\polybot\logs\engine_stderr.log' -WindowStyle Hidden -PassThru
Write-Host "PID: $($p.Id)"
