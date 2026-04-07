@echo off
echo [RESTART] Deteniendo instancias previas...
for /f "tokens=2" %%i in ('tasklist ^| findstr python.exe') do taskkill /PID %%i /F 2>nul
timeout /t 2 /nobreak >nul

echo [RESTART] Limpiando PID stale...
del /f /q logs\engine.pid 2>nul

echo [RESTART] Iniciando engine con PYTHONIOENCODING=utf-8...
set PYTHONIOENCODING=utf-8
start "PolybotEngine" /B C:\Users\W10\AppData\Local\Programs\Python\Python314\python.exe -m engine.main >> logs\engine.log 2>&1

timeout /t 3 /nobreak >nul
echo [RESTART] Verificando...
tasklist | findstr python.exe
echo [RESTART] Listo. Revisar logs\engine.log para confirmar inicio.
