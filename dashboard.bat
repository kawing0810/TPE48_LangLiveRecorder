@echo off
setlocal
cd /d "%~dp0"
echo [dashboard.bat] optional Web dashboard (frozen UX; primary is Tk)
echo [dashboard.bat] preferred port 8787; auto-increment if busy
python dashboard.py --port 8787
endlocal
