@echo off
setlocal
cd %~dp0

set /p langliveid="Enter Lang Live ID: "
if "%langliveid%"=="" goto end

set /p recmode="Mode [live/audio, default live]: "
if "%recmode%"=="" set recmode=live

call record.bat %langliveid% %recmode%

:end
endlocal
