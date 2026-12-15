@echo off
setlocal
cd /d "%~dp0"
start "" pythonw run_alpha7.py
if errorlevel 1 python run_alpha7.py
endlocal
