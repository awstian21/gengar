@echo off
echo Iniciando POLYBOT...
cd /d D:\claude\polybot

echo Arrancando Engine...
start "POLYBOT-ENGINE" venv\Scripts\python run_engine.py

timeout /t 3 /nobreak >nul

echo Arrancando Notifier (Telegram)...
start "POLYBOT-NOTIFIER" venv\Scripts\python run_notifier.py

echo.
echo POLYBOT corriendo en background.
echo Para ver los logs:
echo   - Engine:   type logs\engine.log
echo   - Notifier: type logs\notifier.log
echo.
echo Para detener: cierra las ventanas POLYBOT-ENGINE y POLYBOT-NOTIFIER
pause
