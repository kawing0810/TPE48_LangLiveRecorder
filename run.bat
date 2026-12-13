@echo off
setlocal
cd /d "%~dp0"

echo [run.bat] Alpha6 單一入口：啟動 PySide6 主控台 + checker
start "A6-GUI" cmd /c python pyside_dashboard.py

timeout /t 2 /nobreak >NUL

echo [run.bat] starting checker...
python ttp_checker.py --interval 6

endlocal
