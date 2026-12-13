@echo off
setlocal
cd /d "%~dp0"

echo [run.bat] Alpha5 單一入口：啟動 Tk Dashboard + checker
echo [run.bat] 主控制面＝Tk（A5-TK）；Web 儀表板改為選用（dashboard.bat）

rem Start Tk dashboard first (primary control surface, Round 5c).
start "A5-TK" cmd /c python tkinter_dashboard.py

rem Give Tk a moment to open before checker floods the console.
timeout /t 2 /nobreak >NUL

echo [run.bat] starting checker...
python ttp_checker.py --interval 6

endlocal
