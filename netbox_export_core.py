#!/usr/bin/env python3
"""
Headless NetBox device-type + power-port export (no GUI).
Used by power_audit_cli.py and Docker/CLI runs.
"""
import csv
import datetime
import json
import logging
import os
import random
import sys
import time
from pathlib import Path
from typing import Any, Iterator, Optional
from urllib.parse import parse_qs, urljoin, urlparse

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("NetBoxExportCore")

# Retry for list exports
RETRY_STATUSES = (429, 502, 503, 504)
MAX_RETRIES = 5

# Optional truststore (no Qt)
try:
    import truststore
    TRUSTSTORE_AVAILABLE = True
    _truststore_injected = False
except ImportError:
    TRUSTSTORE_AVAILABLE = False
    _truststore_injected = False


class NetBoxClient:
    """NetBox REST client: device types and power port templates (no Qt)."""
    DEVICE_TYPES_PATH = "/api/dcim/device-types/"
    POWER_PORT_CANDIDATES = [
        ("device_type_id", "/api/dcim/power-port-templates/", "device_type_id"),
        ("device_type", "/api/dcim/power-port-templates/", "device_type"),
        ("nested", "/api/dcim/device-types/{id}/power-port-templates/", None),
    ]

    def __init__(self, base_url: str, token: str, verify_ssl: bool = True, use_truststore: bool = False, timeout: tuple = (15, 60)):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.verify_ssl = verify_ssl
        self.use_truststore = use_truststore and TRUSTSTORE_AVAILABLE
        self.timeout = timeout
        self._session: Optional[requests.Session] = None
        self._power_port_endpoint: Optional[tuple] = None

    def _session_for_request(self) -> requests.Session:
        global _truststore_injected
        if self._session is None:
            if self.use_truststore and not _truststore_injected:
                truststore.inject_into_ssl()
                globals()["_truststore_injected"] = True
            self._session = requests.Session()
            self._session.headers["Authorization"] = f"Token {self.token}"
            self._session.headers["Accept"] = "application/json"
            self._session.verify = self.verify_ssl
        return self._session

    def _request(self, url: str, params: Optional[dict] = None) -> requests.Response:
        s = self._session_for_request()
        if url.startswith("http://") or url.startswith("https://"):
            full_url, req_params = url, None
        else:
            full_url = urljoin(self.base_url + "/", url.lstrip("/"))
            req_params = params or {}
        return s.get(full_url, params=req_params, timeout=self.timeout, verify=self.verify_ssl)

    def _request_with_retry(self, full_url: str) -> requests.Response:
        """GET full_url with retry on 429, 502, 503, 504 and timeouts. Exponential backoff with jitter."""
        s = self._session_for_request()
        last_exc = None
        for attempt in range(MAX_RETRIES):
            try:
                logger.info("Page fetch start: %s", full_url)
                r = s.get(full_url, timeout=self.timeout, verify=self.verify_ssl)
                num_results = 0
                if r.status_code == 200:
                    try:
                        num_results = len(r.json().get("results", []))
                    except Exception:
                        pass
                logger.info("Page fetch end: url=%s status=%s results=%s", full_url, r.status_code, num_results)
                if r.status_code in RETRY_STATUSES and attempt < MAX_RETRIES - 1:
                    last_exc = requests.exceptions.HTTPError(f"HTTP {r.status_code}", response=r)
                    delay = (2 ** attempt) + random.uniform(0, 1)
                    logger.warning("Retryable status %s, backoff %.2fs (attempt %s)", r.status_code, delay, attempt + 1)
                    time.sleep(delay)
                    continue
                r.raise_for_status()
                return r
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
                last_exc = e
                if attempt < MAX_RETRIES - 1:
                    delay = (2 ** attempt) + random.uniform(0, 1)
                    logger.warning("Request error %s, backoff %.2fs (attempt %s)", e, delay, attempt + 1)
                    time.sleep(delay)
                else:
                    raise
        raise last_exc if last_exc else RuntimeError("Paginator retries exhausted")

    def _paginate(self, path: str, params: Optional[dict] = None) -> list:
        params = dict(params or {})
        params.setdefault("limit", 100)
        url = urljoin(self.base_url + "/", path.lstrip("/"))
        out = []
        while url:
            r = self._request(url, params)
            params = {}
            r.raise_for_status()
            data = r.json()
            results = data.get("results", []) if isinstance(data, dict) else []
            out.extend(results)
            url = data.get("next") if isinstance(data, dict) else None
        return out

    def test_connection(self) -> tuple[bool, str]:
        try:
            r = self._get("/api/")
            return (True, "OK") if r.status_code == 200 else (False, f"HTTP {r.status_code}")
        except Exception as e:
            return False, str(e)[:200]

    def _get(self, path: str, params: Optional[dict] = None) -> requests.Response:
        return self._request(path, params)

    def detect_power_port_endpoint(self, sample_device_type_id: int) -> tuple[bool, str]:
        for variant, path, param in self.POWER_PORT_CANDIDATES:
            try:
                if param:
                    r = self._get(path, {param: sample_device_type_id})
                else:
                    r = self._get(path.format(id=sample_device_type_id))
                if r.status_code == 200:
                    self._power_port_endpoint = (variant, path, param)
                    return True, ""
            except Exception:
                continue
        return False, "Power port endpoint not found."

    def get_device_types(self) -> list:
        return self._paginate(self.DEVICE_TYPES_PATH)

    def get_all_power_port_templates(self) -> list:
        if self._power_port_endpoint is None:
            return []
        variant, path, _ = self._power_port_endpoint
        if variant == "nested":
            path = "/api/dcim/power-port-templates/"
        return self._paginate(path, {})

    def get_power_ports_by_device_type_id(self, device_types: list) -> dict:
        templates = self.get_all_power_port_templates()
        power_ports_by_dt_id = {}
        for t in templates:
            dt = t.get("device_type")
            if dt is None:
                continue
            dt_id = dt.get("id") if isinstance(dt, dict) else dt
            if dt_id is not None:
                power_ports_by_dt_id.setdefault(dt_id, []).append(t)
        for dt in device_types:
            dt_id = dt.get("id")
            if dt_id is not None:
                power_ports_by_dt_id.setdefault(dt_id, [])
        return power_ports_by_dt_id


def _parse_limit_offset(url: str) -> tuple[Optional[int], Optional[int]]:
    """Parse limit and offset from URL query string. Returns (limit, offset)."""
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    limit = qs.get("limit")
    offset = qs.get("offset")
    try:
        limit_val = int(limit[0]) if limit else None
    except (TypeError, ValueError, IndexError):
        limit_val = None
    try:
        offset_val = int(offset[0]) if offset else None
    except (TypeError, ValueError, IndexError):
        offset_val = None
    return limit_val, offset_val


def paginate_netbox_list(
    client: NetBoxClient,
    initial_url: str,
) -> Iterator[tuple[dict, dict]]:
    """
    Reusable paginator: accepts list endpoint URL (or path), fetches JSON,
    yields (record, page_meta) for each item in results[], follows 'next' until null.
    page_meta has _raw_list_url, _page_limit, _page_offset.
    """
    url = (
        initial_url
        if initial_url.startswith("http://") or initial_url.startswith("https://")
        else urljoin(client.base_url + "/", initial_url.lstrip("/"))
    )
    while url:
        r = client._request_with_retry(url)
        data = r.json()
        results = data.get("results", []) if isinstance(data, dict) else []
        if not isinstance(results, list):
            results = []
        limit_val, offset_val = _parse_limit_offset(url)
        page_meta = {"_raw_list_url": url, "_page_limit": limit_val, "_page_offset": offset_val}
        for item in results:
            if isinstance(item, dict):
                yield (item, page_meta)
        url = data.get("next") if isinstance(data, dict) else None


CSV_HEADERS = ["Manufacturer", "Model Name", "Power Port", "Name of power port", "Type", "Maximum draw", "Allocated Draw", "Description"]


def _norm(val: Any) -> str:
    if val is None or (isinstance(val, float) and (val != val)):
        return ""
    if isinstance(val, dict):
        return str(val.get("value") or val.get("label") or val.get("name") or "")
    return str(val).strip()


def _manufacturer_from_dt(dt: dict) -> str:
    m = dt.get("manufacturer")
    if m is None:
        return ""
    if isinstance(m, dict):
        return _norm(m.get("name") or m.get("slug") or "")
    return _norm(m)


def _power_port_type_value(pp: dict) -> str:
    t = pp.get("type")
    return _norm(t) if t is not None else ""


def _numeric(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def build_audit_rows(device_types: list, power_ports_by_dt_id: dict) -> list[dict]:
    rows = []
    for dt in device_types:
        dt_id = dt.get("id")
        manufacturer = _manufacturer_from_dt(dt)
        model = _norm(dt.get("model"))
        pp_list = power_ports_by_dt_id.get(dt_id, [])
        count_pp = len(pp_list)
        if not pp_list:
            rows.append({
                "Manufacturer": manufacturer, "Model Name": model, "Power Port": "",
                "Name of power port": "", "Type": "", "Maximum draw": "", "Allocated Draw": "", "Description": "",
            })
            continue
        for idx, pp in enumerate(pp_list, start=1):
            max_draw = _numeric(pp.get("maximum_draw"))
            alloc_draw = _numeric(pp.get("allocated_draw"))
            power_port_label = f"{idx} of {count_pp}" if count_pp > 1 else "1 of 1"
            rows.append({
                "Manufacturer": manufacturer, "Model Name": model, "Power Port": power_port_label,
                "Name of power port": _norm(pp.get("name")), "Type": _power_port_type_value(pp),
                "Maximum draw": str(int(max_draw)) if max_draw is not None else "",
                "Allocated Draw": str(int(alloc_draw)) if alloc_draw is not None else "",
                "Description": _norm(pp.get("description")),
            })
    return rows


def write_csv(rows: list[dict], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_HEADERS)
        w.writeheader()
        w.writerows(rows)


def export_device_types_jsonl(
    base_url: str,
    token: str,
    output_path: Optional[Path] = None,
    output_dir: Optional[Path] = None,
    verify_ssl: bool = True,
    use_timestamped_filenames: bool = False,
) -> Path:
    """
    Stream device types from /api/dcim/device-types/?limit=50 to a JSONL file.
    Preserves raw API objects; adds _source_endpoint, _raw_list_url, _page_limit, _page_offset, _extracted_at.
    Returns path written.
    """
    out_dir = Path(output_dir or (output_path.parent if output_path else "."))
    out_dir.mkdir(parents=True, exist_ok=True)
    if use_timestamped_filenames:
        ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
        path = out_dir / f"device_types_{ts}.jsonl"
    else:
        path = output_path if output_path else out_dir / "device_types.jsonl"
    extracted_at = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    client = NetBoxClient(base_url, token, verify_ssl=verify_ssl)
    count = 0
    with open(path, "w", encoding="utf-8") as f:
        for record, page_meta in paginate_netbox_list(client, "/api/dcim/device-types/?limit=50"):
            obj = dict(record)
            obj["_source_endpoint"] = "dcim/device-types"
            obj["_raw_list_url"] = page_meta["_raw_list_url"]
            obj["_page_limit"] = page_meta["_page_limit"]
            obj["_page_offset"] = page_meta["_page_offset"]
            obj["_extracted_at"] = extracted_at
            f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
            count += 1
    logger.info("Total records written to %s: %d", path, count)
    return path


def export_power_port_templates_jsonl(
    base_url: str,
    token: str,
    output_path: Optional[Path] = None,
    output_dir: Optional[Path] = None,
    verify_ssl: bool = True,
    use_timestamped_filenames: bool = False,
) -> Path:
    """
    Stream power port templates from /api/dcim/power-port-templates/?limit=50 to a JSONL file.
    Preserves raw API objects (including nested device_type); adds metadata fields.
    Returns path written.
    """
    out_dir = Path(output_dir or (output_path.parent if output_path else "."))
    out_dir.mkdir(parents=True, exist_ok=True)
    if use_timestamped_filenames:
        ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
        path = out_dir / f"power_port_templates_{ts}.jsonl"
    else:
        path = output_path if output_path else out_dir / "power_port_templates.jsonl"
    extracted_at = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    client = NetBoxClient(base_url, token, verify_ssl=verify_ssl)
    count = 0
    with open(path, "w", encoding="utf-8") as f:
        for record, page_meta in paginate_netbox_list(client, "/api/dcim/power-port-templates/?limit=50"):
            obj = dict(record)
            obj["_source_endpoint"] = "dcim/power-port-templates"
            obj["_raw_list_url"] = page_meta["_raw_list_url"]
            obj["_page_limit"] = page_meta["_page_limit"]
            obj["_page_offset"] = page_meta["_page_offset"]
            obj["_extracted_at"] = extracted_at
            f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
            count += 1
    logger.info("Total records written to %s: %d", path, count)
    return path


def run_export(base_url: str, token: str, output_path: Path, verify_ssl: bool = True, dry_run: bool = False) -> int:
    """Run device-type + power-port export. Returns 0 on success."""
    if dry_run:
        # Stub output when no creds / dry-run
        stub = [
            {"Manufacturer": "(dry-run)", "Model Name": "(no NetBox)", "Power Port": "", "Name of power port": "", "Type": "", "Maximum draw": "", "Allocated Draw": "", "Description": ""},
        ]
        write_csv(stub, output_path)
        logger.info("Dry-run: wrote stub CSV to %s", output_path)
        return 0
    if not base_url or not token:
        stub = [
            {"Manufacturer": "(no credentials)", "Model Name": "Set NETBOX_URL and NETBOX_TOKEN", "Power Port": "", "Name of power port": "", "Type": "", "Maximum draw": "", "Allocated Draw": "", "Description": ""},
        ]
        write_csv(stub, output_path)
        logger.warning("No NetBox URL/token; wrote stub CSV to %s", output_path)
        return 0
    try:
        client = NetBoxClient(base_url, token, verify_ssl=verify_ssl)
        device_types = client.get_device_types()
        if not device_types:
            write_csv([], output_path)
            return 0
        ok, err = client.detect_power_port_endpoint(device_types[0]["id"])
        if not ok:
            logger.error(err)
            return 1
        power_ports_by_dt_id = client.get_power_ports_by_device_type_id(device_types)
        rows = build_audit_rows(device_types, power_ports_by_dt_id)
        write_csv(rows, output_path)
        logger.info("Wrote %d rows to %s", len(rows), output_path)
        return 0
    except Exception as e:
        logger.exception("%s", e)
        return 1
