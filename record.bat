@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

if "%~1"=="" (
  echo [record.bat] Usage: record.bat ^<room_id^> [live^|audio]
  goto end
)

set "MODE=%~2"
if "%MODE%"=="" set "MODE=live"

if /I "!MODE!"=="audio" (
  rem Default: bypass loopback when config audio_record_engine=bypass (see config.json).
  findstr /I /C:"\"audio_record_engine\": \"hls\"" config.json >NUL 2>NUL
  if errorlevel 1 (
    echo [record.bat] audio -^> record_bypass.bat %~1
    call record_bypass.bat %~1
    goto end
  )
  set "TITLE=A5-AUDIO %~1"
  set "PYMODE=audio"
) else (
  set "TITLE=A5-LIVE %~1"
  set "PYMODE=live"
)

tasklist /V /fi "imagename eq python.exe" /fo csv 2>NUL | find /i "!TITLE!" > NUL
if "!ERRORLEVEL!"=="0" (
  echo [record.bat] already running !TITLE!
) else (
  echo start ttp_recorder.py %1 --mode !PYMODE!
  cmd.exe /c start "!TITLE!" python ttp_recorder.py %1 --mode !PYMODE!
)

rem Sync pure-Python HLS backup (prototype; formal delivery is 6.0).
rem Opt-in only: set ENABLE_BACKUP=1 to run alongside main recorder.
if /I "%ENABLE_BACKUP%"=="1" (
  if /I not "%SKIP_BACKUP%"=="1" (
    echo [record.bat] sync backup: backup.bat %1 !PYMODE!
    call backup.bat %1 !PYMODE!
  )
)

:end
endlocal
