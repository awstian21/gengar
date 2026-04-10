@echo off
chcp 65001 >nul 2>&1
echo.
echo  GENGAR OS — Configuracion de Acceso Remoto
echo  ============================================
echo.
set /p URL="Ingresa la URL del servidor (ej: http://192.168.1.5:3000): "

if "%URL%"=="" (
  echo Error: URL no puede estar vacia.
  pause
  exit /b 1
)

python -c "import json,sys; c=json.load(open('config.json','r',encoding='utf-8')); c['mode']='remote'; c['remoteUrl']='%URL%'; json.dump(c,open('config.json','w',encoding='utf-8'),indent=2); print('Config guardada correctamente!')"

if errorlevel 1 (
  echo Error al guardar la configuracion. Asegurate de tener Python en el PATH.
  pause
  exit /b 1
)

echo.
echo  Modo: REMOTO
echo  URL:  %URL%
echo.
echo  Ejecuta GENGAR_OS.exe para abrir el dashboard en modo remoto.
echo  Para volver a modo local, edita config.json y cambia "mode" a "local".
echo.
pause
