@echo off
setlocal
"%~dp0python\python.exe" -m export_server.windows_controller %*
set "result=%ERRORLEVEL%"
if not "%result%"=="0" pause
exit /b %result%
