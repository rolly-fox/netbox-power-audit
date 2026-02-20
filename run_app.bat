@echo off
cd /d "%~dp0"

set PY=
REM This project's venv (if you already ran setup)
if exist "%~dp0venv\Scripts\python.exe" set "PY=%~dp0venv\Scripts\python.exe"
REM Your VDI / portable paths (if no venv)
if not defined PY if exist "C:\Users\RolandoR\WinPython\WPy64-31241\python-3.12.4.amd64\python.exe" set "PY=C:\Users\RolandoR\WinPython\WPy64-31241\python-3.12.4.amd64\python.exe"
if not defined PY if exist "C:\Users\RolandoR\WinPython\WPy64-31241\python.exe" set "PY=C:\Users\RolandoR\WinPython\WPy64-31241\python.exe"
if not defined PY if exist "C:\Users\RolandoR\python-portable\py313\python.exe" set "PY=C:\Users\RolandoR\python-portable\py313\python.exe"
if not defined PY where python >nul 2>&1 && set PY=python
if not defined PY where py >nul 2>&1 && set PY=py
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"

if not defined PY goto nopy
if "%PY%"=="py" (
    py -3 netbox_power_port_audit_app.py
) else if "%PY%"=="python" (
    python netbox_power_port_audit_app.py
) else (
    "%PY%" netbox_power_port_audit_app.py
)
goto end

:nopy
echo Python was not found on PATH or in common install locations.
echo.
echo 1. Install Python from https://www.python.org/downloads/
echo    Make sure to check "Add Python to PATH" during install.
echo.
echo 2. Or open a terminal where Python works and run:
echo    cd "%CD%"
echo    python netbox_power_port_audit_app.py
echo.
pause
exit /b 1

:end
