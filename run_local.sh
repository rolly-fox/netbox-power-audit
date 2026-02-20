#!/usr/bin/env bash
# Convenience runner for local dev. Uses repo Python; output dir defaults to ./output or POWER_AUDIT_OUTPUT_DIR.
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
OUT="${POWER_AUDIT_OUTPUT_DIR:-./output}"
mkdir -p "$OUT"
export POWER_AUDIT_OUTPUT_DIR="$OUT"

if ! command -v python3 &>/dev/null; then
  echo "python3 not found"
  exit 1
fi

# Install deps if needed
pip install -q requests truststore 2>/dev/null || true

echo "Output directory: $OUT"
echo "Example: python3 power_audit_cli.py export-netbox --dry-run -o $OUT/export.csv"
python3 power_audit_cli.py "$@"
