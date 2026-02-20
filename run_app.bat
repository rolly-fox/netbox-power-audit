@echo off
cd /d "%~dp0"
if exist "venv\Scripts\python.exe" (
  venv\Scripts\python.exe netbox_power_port_audit_app.py
  goto :eof
)
py netbox_power_port_audit_app.py 2>nul && goto :eof
python netbox_power_port_audit_app.py 2>nul && goto :eof
python3 netbox_power_port_audit_app.py 2>nul && goto :eof
echo Python not found. Install Python and add it to PATH, or use the project venv.
pause
