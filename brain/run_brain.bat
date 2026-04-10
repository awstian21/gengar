@echo off
chcp 65001 >nul
cd /d D:\claude\polybot
call venv\Scripts\activate
python brain/strategy_brain.py %*
pause
