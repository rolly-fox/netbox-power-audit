# Running the Power Audit

## Linux executable (PyInstaller)

- **Location:** `/mnt/data/dist/pyinstaller/linux/power_audit/` (folder containing `power_audit` binary and libs).
- **Run locally:**
  ```bash
  export POWER_AUDIT_OUTPUT_DIR=/mnt/data
  /mnt/data/dist/pyinstaller/linux/power_audit/power_audit export-netbox -o /mnt/data/export.csv
  /mnt/data/dist/pyinstaller/linux/power_audit/power_audit audit-power --dry-run
  /mnt/data/dist/pyinstaller/linux/power_audit/power_audit research-targets --dry-run 3
  ```
- **Systemd:** Use the example unit file at `/mnt/data/dist/power-audit.service`. Copy to `/etc/systemd/system/`, create `/etc/power-audit/power-audit.env` with `NETBOX_URL` and `NETBOX_TOKEN`, then `systemctl enable --now power-audit`.

## Docker image

- **Load image:** `docker load -i /mnt/data/dist/docker_power_audit_image.tar`
- **Run with env and volume:**
  ```bash
  export NETBOX_URL=https://netbox.example.com
  export NETBOX_TOKEN=your-token
  docker run --rm -e NETBOX_URL -e NETBOX_TOKEN -v /mnt/data:/mnt/data power-audit:latest export-netbox -o /mnt/data/export.csv
  docker run --rm -v /mnt/data:/mnt/data power-audit:latest audit-power --dry-run
  docker run --rm -v /mnt/data:/mnt/data power-audit:latest research-targets --dry-run 5
  ```
- Use `run_docker.sh` from `/mnt/data/dist/run_docker.sh` for convenience (pass subcommand and args).

## Verifying checksums

```bash
cd /mnt/data/dist
sha256sum -c checksums.txt
```

## Updating dependencies and rebuilding

1. Edit `requirements.txt` in the repo (add/change versions).
2. Rebuild Docker: `docker build -t power-audit:latest .`
3. Rebuild PyInstaller (inside a Linux container):  
   `docker run --rm -v /mnt/data/dist:/out -w /build -e OUT=/out python:3.10-slim bash -c "pip install pyinstaller requests truststore && pyinstaller --specpath /tmp --distpath \$OUT/pyinstaller/linux --workpath /tmp/build --specpath /tmp power_audit.spec"`
4. Regenerate checksums: `sha256sum /mnt/data/dist/pyinstaller/linux/power_audit/* > /mnt/data/dist/checksums.txt`

## Stub / dry-run

Without NetBox credentials, run with `--dry-run` to produce stub CSV/output under `/mnt/data`.
