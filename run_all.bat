@echo off
REM One-click launcher for Windows. Double-click this file, or run from CMD.
REM It just delegates to run_all.ps1 in PowerShell.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_all.ps1"
pause
