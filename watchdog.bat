@echo off

set CD="%~dp0"
cd %~dp0

tasklist /V /fi "imagename eq python.exe" 2>NUL | find /i "A5 Lang Recorder Checker" >NUL
if "%ERRORLEVEL%"=="0" GOTO end
if "%ERRORLEVEL%"=="1" GOTO launch

:launch
cmd.exe /c start %~dp0/run.bat

:end
