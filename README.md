# NetBox Power Port Audit

Desktop app (PySide6) to audit NetBox **device types** and their **power port templates**. Read-only: fetches data and exports to CSV.

## Features

- Fetch all device types and power port templates from NetBox
- Export to CSV: Manufacturer, Model Name, Power Port, Name, Type, Maximum draw, Allocated Draw, Description
- **JSONL exports** (written alongside the CSV when you run Audit): audit rows (`.jsonl`) and raw device types (`.device_types.raw.jsonl`), same folder and base name as the CSV you choose
- Sync with NetBox (incremental) and persistent cache
- Settings: NetBox URL, API token (keyring), SSL options

## Run

```powershell
cd c:\Users\RolandoR\power
.\venv\Scripts\Activate.ps1
python netbox_power_port_audit_app.py
```

Or double-click `run_app.bat` (after creating venv once). See `RUN_INSTRUCTIONS.md` for VDI/portable Python setup.

### Where export files are saved

When you run **Audit Device Type Power Ports** and pick a CSV path, the app writes three files in **the same folder** with the **same base name**:

| You choose (example) | Also written |
|----------------------|---------------|
| `C:\Reports\audit.csv` | `C:\Reports\audit.jsonl` (power port audit rows) |
| | `C:\Reports\audit.device_types.raw.jsonl` (raw NetBox device types) |

So the JSONL files are always next to the CSV you selected.

## Requirements

- Python 3.10+
- PySide6, requests, truststore, keyring (see `requirements.txt`)

## Distribution and run/test guide

- **CLI (headless):** `power_audit_cli.py` provides subcommands `export-netbox`, `audit-power`, `research-targets --dry-run N`. Use for automation and Docker.
- **Run locally (dev):** `./run_local.sh export-netbox --dry-run` (or from repo: `python power_audit_cli.py export-netbox --dry-run -o ./output/export.csv`).
- **Docker:** Build with `docker build -t power-audit:latest .`. Run with `./run_docker.sh export-netbox -o /mnt/data/export.csv` (or pass env NETBOX_URL, NETBOX_TOKEN).
- **Full dist (Linux):** Run `DIST_DIR=/mnt/data/dist ./build_dist.sh` on Linux to produce PyInstaller executable, Docker image tar, checksums, and docs under `/mnt/data/dist`. See `dist/RUNNING.md` and `dist/build_error.txt` if the build was only partially run (e.g. on Windows).
