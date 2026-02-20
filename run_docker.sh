#!/usr/bin/env bash
# Run power-audit Docker image with env overrides and /mnt/data mount.
# Example env: NETBOX_URL, NETBOX_TOKEN, OPENAI_API_KEY, SEARCH_API_PROVIDER, POWER_AUDIT_OUTPUT_DIR
set -e
IMAGE="${POWER_AUDIT_IMAGE:-power-audit:latest}"
DATA="${POWER_AUDIT_DATA:-/mnt/data}"
docker run --rm -it \
  -e NETBOX_URL="${NETBOX_URL:-}" \
  -e NETBOX_TOKEN="${NETBOX_TOKEN:-}" \
  -e OPENAI_API_KEY="${OPENAI_API_KEY:-}" \
  -e SEARCH_API_PROVIDER="${SEARCH_API_PROVIDER:-}" \
  -e POWER_AUDIT_OUTPUT_DIR=/mnt/data \
  -v "${DATA}:/mnt/data" \
  "$IMAGE" "$@"

# Example commands (run after the above, or pass as args):
#  docker run ... power-audit:latest export-netbox -o /mnt/data/export.csv
#  docker run ... power-audit:latest audit-power --dry-run
#  docker run ... power-audit:latest research-targets --dry-run 3
