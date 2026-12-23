@echo off
rem Starts Emerus with a console window showing logs. Logs never include what you said.
cd /d "%~dp0"
".venv\Scripts\python.exe" -m emerus --debug %*
pause
