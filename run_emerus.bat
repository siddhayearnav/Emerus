@echo off
rem Starts Emerus without a console window. Use run_emerus_debug.bat to see logs.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Emerus is not set up yet. Run: powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m emerus %*
