@echo off
rem CrownBot app: one window for the team on this server (status, check and fix, assistant). Reads files only.
cd /d "%~dp0"
set "PY="
where pythonw >nul 2>&1
if not errorlevel 1 set "PY=pythonw"
if not defined PY for /d %%d in ("%ProgramFiles%\Python3*") do if exist "%%~fd\pythonw.exe" set "PY=%%~fd\pythonw.exe"
if not defined PY for /d %%d in ("%LocalAppData%\Programs\Python\Python3*") do if exist "%%~fd\pythonw.exe" set "PY=%%~fd\pythonw.exe"
if not defined PY set "PY=pyw"
start "" "%PY%" crownbot_app.py
