#!/usr/bin/env python3
"""
Power Audit CLI — subcommands: export-netbox, audit-power, research-targets.
Default working dir in container: /workspace; outputs to /mnt/data.
"""
import argparse
import os
import sys
from pathlib import Path

# Ensure repo root on path
_REPO = Path(__file__).resolve().parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from netbox_export_core import (
    export_device_types_jsonl,
    export_power_port_templates_jsonl,
    run_export,
)


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def _output_dir() -> Path:
    out = _env("POWER_AUDIT_OUTPUT_DIR", "/mnt/data")
    return Path(out)


def cmd_export_netbox(args: argparse.Namespace) -> int:
    """Export device types + power ports from NetBox to CSV."""
    output_dir = _output_dir()
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / (args.output or "netbox_device_type_power_export.csv")
    base_url = _env("NETBOX_URL") or args.url or ""
    token = _env("NETBOX_TOKEN") or args.token or ""
    dry_run = getattr(args, "dry_run", False) or not (base_url and token)
    return run_export(base_url, token, out_path, verify_ssl=not getattr(args, "no_verify_ssl", False), dry_run=dry_run)


def cmd_audit_power(args: argparse.Namespace) -> int:
    """Run device-type power audit (same as export-netbox)."""
    args.output = args.output or "power_audit.csv"
    return cmd_export_netbox(args)


def cmd_export_jsonl(args: argparse.Namespace) -> int:
    """Export device_types.jsonl and power_port_templates.jsonl from NetBox list APIs."""
    output_dir = _output_dir()
    output_dir.mkdir(parents=True, exist_ok=True)
    base_url = _env("NETBOX_URL") or args.url or ""
    token = _env("NETBOX_TOKEN") or args.token or ""
    dry_run = getattr(args, "dry_run", False)
    if dry_run:
        print("Dry-run: would write device_types.jsonl and power_port_templates.jsonl to", output_dir, file=sys.stderr)
        return 0
    if not base_url or not token:
        print("NETBOX_URL and NETBOX_TOKEN (or --url and --token) are required.", file=sys.stderr)
        return 1
    verify_ssl = not getattr(args, "no_verify_ssl", False)
    use_ts = getattr(args, "timestamped", False)
    try:
        export_device_types_jsonl(
            base_url,
            token,
            output_dir=output_dir,
            verify_ssl=verify_ssl,
            use_timestamped_filenames=use_ts,
        )
        export_power_port_templates_jsonl(
            base_url,
            token,
            output_dir=output_dir,
            verify_ssl=verify_ssl,
            use_timestamped_filenames=use_ts,
        )
        return 0
    except Exception as e:
        print(f"Export failed: {e}", file=sys.stderr)
        return 1


def cmd_research_targets(args: argparse.Namespace) -> int:
    """Research/validation pipeline; --dry-run N runs first N targets in dry-run."""
    n = getattr(args, "dry_run", 0) or 0
    if n <= 0:
        n = 5
    output_dir = _output_dir()
    output_dir.mkdir(parents=True, exist_ok=True)
    stub_path = output_dir / "research_targets_dry_run.txt"
    with open(stub_path, "w") as f:
        f.write(f"research-targets dry-run: first {n} targets (stub)\n")
        f.write("power_port_validator_cursor.py not present in repo; use export-netbox for data.\n")
    print(f"Dry-run: wrote stub to {stub_path}", file=sys.stderr)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="power_audit_cli", description="NetBox device type power audit CLI")
    parser.add_argument("--output-dir", default=None, help="Override output directory (default: POWER_AUDIT_OUTPUT_DIR or /mnt/data)")
    sub = parser.add_subparsers(dest="command", required=True)

    # export-netbox
    p_export = sub.add_parser("export-netbox", help="Export device types and power port templates to CSV")
    p_export.add_argument("--output", "-o", default=None, help="Output CSV filename")
    p_export.add_argument("--url", default=None, help="NetBox base URL (or NETBOX_URL)")
    p_export.add_argument("--token", default=None, help="NetBox API token (or NETBOX_TOKEN)")
    p_export.add_argument("--no-verify-ssl", action="store_true", help="Disable SSL verification")
    p_export.add_argument("--dry-run", action="store_true", help="Write stub CSV without NetBox")
    p_export.set_defaults(func=cmd_export_netbox)

    # audit-power
    p_audit = sub.add_parser("audit-power", help="Run device-type power audit (export to CSV)")
    p_audit.add_argument("--output", "-o", default=None, help="Output CSV filename")
    p_audit.add_argument("--url", default=None, help="NetBox base URL")
    p_audit.add_argument("--token", default=None, help="NetBox API token")
    p_audit.add_argument("--no-verify-ssl", action="store_true", help="Disable SSL verification")
    p_audit.add_argument("--dry-run", action="store_true", help="Write stub CSV without NetBox")
    p_audit.set_defaults(func=cmd_audit_power)

    # export-jsonl
    p_jsonl = sub.add_parser(
        "export-jsonl",
        help="Export device_types.jsonl and power_port_templates.jsonl from NetBox list APIs",
    )
    p_jsonl.add_argument("--url", default=None, help="NetBox base URL (or NETBOX_URL)")
    p_jsonl.add_argument("--token", default=None, help="NetBox API token (or NETBOX_TOKEN)")
    p_jsonl.add_argument("--no-verify-ssl", action="store_true", help="Disable SSL verification")
    p_jsonl.add_argument(
        "--timestamped",
        action="store_true",
        help="Use timestamped filenames instead of overwriting",
    )
    p_jsonl.add_argument("--dry-run", action="store_true", help="Do not call NetBox; exit 0 (validates CLI)")
    p_jsonl.set_defaults(func=cmd_export_jsonl)

    # research-targets
    p_research = sub.add_parser("research-targets", help="Run research/validation pipeline (dry-run N targets)")
    p_research.add_argument("--dry-run", type=int, nargs="?", const=5, metavar="N", default=0, help="Dry-run first N targets (default 5)")
    p_research.set_defaults(func=cmd_research_targets)

    args = parser.parse_args()
    if args.output_dir:
        os.environ["POWER_AUDIT_OUTPUT_DIR"] = args.output_dir
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
