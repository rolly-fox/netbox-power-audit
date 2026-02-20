# NetBox Power Port Audit

Desktop app (PySide6) to audit NetBox **device types** and their **power port templates**. Read-only: fetches data and exports to CSV.

## Features

- Fetch all device types and power port templates from NetBox
- Export to CSV: Manufacturer, Model Name, Power Port, Name, Type, Maximum draw, Allocated Draw, Description
- Sync with NetBox (incremental) and persistent cache
- Settings: NetBox URL, API token (keyring), SSL options

## Run

```powershell
cd c:\Users\RolandoR\power
.\venv\Scripts\Activate.ps1
python netbox_power_port_audit_app.py
```

Or double-click `run_app.bat` (after creating venv once). See `RUN_INSTRUCTIONS.md` for VDI/portable Python setup.

## Requirements

- Python 3.10+
- PySide6, requests, truststore, keyring (see `requirements.txt`)
