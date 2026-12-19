@echo off
start "360-export-server worker" "%~dp0python\python.exe" -m export_server.windows_worker %*
