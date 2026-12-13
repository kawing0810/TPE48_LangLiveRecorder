@echo off
setlocal
cd /d %~dp0

set /p langliveid="Enter Lang Live ID (HLS backup, no ffmpeg): "
if "%langliveid%"=="" goto end

set /p recmode="Mode [live/audio, default live]: "
if "%recmode%"=="" set recmode=live

call backup.bat %langliveid% %recmode%

:end
endlocal
