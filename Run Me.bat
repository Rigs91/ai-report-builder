@echo off
setlocal
cd /d "%~dp0"

powershell.exe -NoLogo -ExecutionPolicy Bypass -File "%~dp0scripts\run-me.ps1" %*
set "exitCode=%ERRORLEVEL%"

if not "%exitCode%"=="0" (
  echo.
  echo Startup failed with exit code %exitCode%.
  pause
)

exit /b %exitCode%
