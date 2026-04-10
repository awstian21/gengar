@echo off
chcp 65001 >nul 2>&1
echo.
echo  GENGAR OS — Restaurar Modo Local
echo  =================================
echo.
python -c "import json; c=json.load(open('config.json','r',encoding='utf-8')); c['mode']='local'; json.dump(c,open('config.json','w',encoding='utf-8'),indent=2); print('Modo cambiado a LOCAL')"
echo.
echo  Ejecuta GENGAR_OS.exe para arrancar todo localmente.
echo.
pause
