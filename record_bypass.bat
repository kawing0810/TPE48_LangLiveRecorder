@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

if /I "%~1"=="--list-devices" (
  python ttp_audio_bypass.py 0 --list-devices
  goto end
)

if "%~1"=="" (
  echo [record_bypass.bat] Usage:
  echo   record_bypass.bat ^<room_id^> [duration_seconds]
  echo   record_bypass.bat --list-devices
  echo.
  echo Default: WASAPI speaker loopback ^(no DeskIn^).
  echo Records whatever your default playback device is playing
  echo ^(BlueStacks sound must go to that speaker^).
  echo.
  echo Optional DeskIn/VB-Cable:
  echo   python ttp_audio_bypass.py ^<uid^> --engine dshow --device DeskIn
  goto end
)

set "UID=%~1"
set "DUR=%~2"
set "TITLE=A5-BYPASS %UID%"

tasklist /V /fi "imagename eq python.exe" /fo csv 2>NUL | find /i "!TITLE!" > NUL
if "!ERRORLEVEL!"=="0" (
  echo [record_bypass.bat] already running !TITLE!
  goto end
)

if "%DUR%"=="" (
  echo start ttp_audio_bypass.py %UID% --engine loopback
  cmd.exe /c start "!TITLE!" python ttp_audio_bypass.py %UID% --engine loopback
) else (
  echo start ttp_audio_bypass.py %UID% --engine loopback --duration %DUR%
  cmd.exe /c start "!TITLE!" python ttp_audio_bypass.py %UID% --engine loopback --duration %DUR%
)

:end
endlocal
