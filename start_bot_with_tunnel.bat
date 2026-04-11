@echo off
title GENGAR OS + Tunnel
echo ============================================
echo  GENGAR OS — Bot + Dashboard Tunnel
echo ============================================
echo.

REM Start the sync loop in background (syncs logs to public/data every 5 min)
start "GENGAR Sync" powershell -WindowStyle Minimized -Command "while($true) { try { Invoke-WebRequest -Uri 'http://localhost:8000/api/sync' -UseBasicParsing | Out-Null } catch {} ; Start-Sleep 300 }"

REM Start the tunnel (will print URL to console)
echo Iniciando tunnel... (la URL aparecera abajo)
echo.
npx --yes localtunnel --port 8000

pause
