"""Smoke test: CLI --help for each subcommand returns 0."""
import subprocess
import sys
from pathlib import Path

# repo root
ROOT = Path(__file__).resolve().parent.parent


def test_cli_help_returns_zero():
    cli = ROOT / "power_audit_cli.py"
    assert cli.exists(), f"CLI not found: {cli}"
    r = subprocess.run([sys.executable, str(cli), "--help"], capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, f"main --help failed: {r.stderr}"


def test_export_netbox_help_returns_zero():
    cli = ROOT / "power_audit_cli.py"
    r = subprocess.run([sys.executable, str(cli), "export-netbox", "--help"], capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0


def test_audit_power_help_returns_zero():
    cli = ROOT / "power_audit_cli.py"
    r = subprocess.run([sys.executable, str(cli), "audit-power", "--help"], capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0


def test_export_jsonl_help_returns_zero():
    cli = ROOT / "power_audit_cli.py"
    r = subprocess.run([sys.executable, str(cli), "export-jsonl", "--help"], capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0


def test_research_targets_help_returns_zero():
    cli = ROOT / "power_audit_cli.py"
    r = subprocess.run([sys.executable, str(cli), "research-targets", "--help"], capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0
