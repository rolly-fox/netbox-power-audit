#!/usr/bin/env bash
# Build distribution: PyInstaller (Linux), Docker image, checksums, docs.
# Usage: DIST_DIR=/mnt/data/dist ./build_dist.sh
# Logs to $DIST_DIR/build.log
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
DIST_DIR="${DIST_DIR:-/mnt/data/dist}"
mkdir -p "$DIST_DIR/pyinstaller/linux" "$DIST_DIR/tests"
exec 1> >(tee -a "$DIST_DIR/build.log") 2>&1
echo "=== Build started $(date) ==="

# Copy static artifacts
cp -f RUNNING.md "$DIST_DIR/"
cp -f .env.example "$DIST_DIR/"
cp -f run_local.sh "$DIST_DIR/" && chmod +x "$DIST_DIR/run_local.sh"
cp -f run_docker.sh "$DIST_DIR/" && chmod +x "$DIST_DIR/run_docker.sh"
cp -f requirements.txt "$DIST_DIR/"
cp -f power-audit.service.example "$DIST_DIR/power-audit.service"
mkdir -p "$DIST_DIR/tests"
cp -f tests/test_cli_smoke.py "$DIST_DIR/tests/"
echo "Static artifacts copied."

# Smoke test (CLI --help)
run_smoke() {
  python3 power_audit_cli.py --help && \
  python3 power_audit_cli.py export-netbox --help && \
  python3 power_audit_cli.py audit-power --help && \
  python3 power_audit_cli.py research-targets --help
}
run_smoke > "$DIST_DIR/test_output.log" 2>&1 && echo "CLI smoke: OK" || echo "CLI smoke: FAIL (see test_output.log)"

# Dry-run stub export (no creds)
POWER_AUDIT_OUTPUT_DIR="$DIST_DIR" python3 power_audit_cli.py export-netbox --dry-run -o "$DIST_DIR/stub_export.csv" || true
test -f "$DIST_DIR/stub_export.csv" && echo "Stub export: OK" || echo "Stub export: skipped"

# Docker build
if command -v docker &>/dev/null; then
  docker build -t power-audit:latest . && docker save -o "$DIST_DIR/docker_power_audit_image.tar" power-audit:latest && echo "Docker image: saved"
else
  echo "Docker not found; skipping image build"
fi

# PyInstaller (Linux) inside Docker
if command -v docker &>/dev/null; then
  docker run --rm \
    -v "$SCRIPT_DIR:/src:ro" \
    -v "$DIST_DIR/pyinstaller/linux:/out" \
    -w /src \
    python:3.10-slim bash -c '
      apt-get update -qq && apt-get install -y -qq build-essential >/dev/null
      pip install -q pyinstaller requests truststore
      pyinstaller --distpath /out --workpath /tmp/build --specpath /tmp --clean power_audit.spec 2>/dev/null || true
      if [ -f /out/power_audit/power_audit ]; then echo "PyInstaller: OK"; else echo "PyInstaller: FAIL"; exit 1; fi
    ' && echo "PyInstaller: done" || echo "PyInstaller: failed (see build.log)"
else
  echo "Docker not found; skipping PyInstaller"
fi

# Checksums
: > "$DIST_DIR/checksums.txt"
for f in "$DIST_DIR"/pyinstaller/linux/power_audit/*; do
  [ -f "$f" ] && (cd "$DIST_DIR" && sha256sum "pyinstaller/linux/power_audit/$(basename "$f")" >> checksums.txt)
done
[ -f "$DIST_DIR/docker_power_audit_image.tar" ] && (cd "$DIST_DIR" && sha256sum docker_power_audit_image.tar >> checksums.txt)
echo "Checksums written."

# Build summary
PYEXE=""
[ -f "$DIST_DIR/pyinstaller/linux/power_audit/power_audit" ] && PYEXE="$DIST_DIR/pyinstaller/linux/power_audit"
DOCKERTAR=""
[ -f "$DIST_DIR/docker_power_audit_image.tar" ] && DOCKERTAR="$DIST_DIR/docker_power_audit_image.tar"
export DIST_DIR PYEXE DOCKERTAR
python3 << 'PYEOF'
import json, os
d = os.environ["DIST_DIR"]
artifacts = [d + "/RUNNING.md", d + "/requirements.txt", d + "/checksums.txt", d + "/test_output.log",
             d + "/run_local.sh", d + "/run_docker.sh", d + "/power-audit.service", d + "/.env.example",
             d + "/tests/test_cli_smoke.py"]
if os.path.exists(d + "/pyinstaller/linux/power_audit"):
    artifacts.append(d + "/pyinstaller/linux/power_audit")
if os.path.exists(d + "/docker_power_audit_image.tar"):
    artifacts.append(d + "/docker_power_audit_image.tar")
with open(d + "/build_summary.json", "w") as f:
    json.dump({
        "pyinstaller_executable": os.environ.get("PYEXE") or None,
        "docker_image_tar": os.environ.get("DOCKERTAR") or None,
        "artifacts": artifacts,
        "checksums_file": d + "/checksums.txt",
        "duration_seconds": 0
    }, f, indent=2)
PYEOF
echo "Build summary: $DIST_DIR/build_summary.json"
echo "=== Build finished $(date) ==="
