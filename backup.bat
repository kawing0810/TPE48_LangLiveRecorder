@echo off
setlocal EnableDelayedExpansion
cd /d %~dp0

if "%~1"=="" (
  echo [backup.bat] Usage: backup.bat ^<room_id^> [live^|audio]
  echo [backup.bat] Pure-Python HLS backup — no ffmpeg required.
  exit /b 1
)

set MODE=%~2
if "%MODE%"=="" set MODE=live
set MODE=!MODE: =!
if /I "!MODE!"=="audio" (
  echo [backup.bat] audio backup disabled
  exit /b 3
)

set PYMODE=live
set TITLE=A5-BAK-Y %~1

tasklist /V /FI "IMAGENAME eq python.exe" 2>NUL | findstr /I /C:"!TITLE!" >NUL
if !ERRORLEVEL! EQU 0 (
  echo [backup.bat] already running !TITLE!
  exit /b 0
)

echo start ttp_backup.py %1 --mode !PYMODE!
cmd.exe /c start "!TITLE!" python ttp_backup.py %1 --mode !PYMODE!

endlocal
