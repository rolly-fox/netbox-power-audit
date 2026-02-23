#!/usr/bin/env python3
"""
NetBox Power Port Audit - MVP desktop app.
Read-only: fetches device types and power port templates; exports to CSV and JSONL
(audit rows JSONL and raw device types JSONL with full NetBox fields).
"""

import csv
import datetime
import hashlib
import json
import logging
import ssl
import sys
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin

import requests

try:
    import truststore
    TRUSTSTORE_AVAILABLE = True
    _truststore_injected = False
except ImportError:
    TRUSTSTORE_AVAILABLE = False
    _truststore_injected = False

try:
    import keyring
    KEYRING_AVAILABLE = True
except ImportError:
    KEYRING_AVAILABLE = False

from netbox_export_core import (
    export_device_types_jsonl,
    export_power_port_templates_jsonl,
)

from PySide6.QtCore import QSettings, QStandardPaths, QThread, Signal, Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QCheckBox,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

# -----------------------------------------------------------------------------
# Logging (no token or sensitive data)
# -----------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("NetBoxPowerPortAudit")

# Keyring service name
KEYRING_SERVICE = "NetBox Power Port Audit"
KEYRING_KEY = "netbox_api_token"

# QSettings keys
SETTINGS_ORG = "NetBoxPowerPortAudit"
SETTINGS_APP = "PowerPortAudit"
SETTINGS_URL = "netbox_url"
SETTINGS_VERIFY_SSL = "verify_ssl"
SETTINGS_USE_TRUSTSTORE = "use_truststore"
SETTINGS_CACHE_ENABLED = "cache_enabled"
SETTINGS_CACHE_TTL = "cache_ttl_minutes"
SETTINGS_LAST_SYNC_TIME = "last_sync_time"  # float timestamp for display


# -----------------------------------------------------------------------------
# NetBoxClient
# -----------------------------------------------------------------------------
class NetBoxClient:
    """NetBox REST API client: device types, power port templates, pagination, endpoint detection."""

    DEVICE_TYPES_PATH = "/api/dcim/device-types/"
    POWER_PORT_CANDIDATES = [
        ("device_type_id", "/api/dcim/power-port-templates/", "device_type_id"),
        ("device_type", "/api/dcim/power-port-templates/", "device_type"),
        ("nested", "/api/dcim/device-types/{id}/power-port-templates/", None),
    ]

    def __init__(
        self,
        base_url: str,
        token: str,
        verify_ssl: bool = True,
        use_truststore: bool = True,
        timeout: tuple = (15, 60),
    ):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.verify_ssl = verify_ssl
        self.use_truststore = use_truststore and TRUSTSTORE_AVAILABLE
        self.timeout = timeout
        self._session: Optional[requests.Session] = None
        self._power_port_endpoint: Optional[tuple] = None  # (variant, path, param_name or None)

    def _session_for_request(self) -> requests.Session:
        global _truststore_injected
        if self._session is None:
            if self.use_truststore and TRUSTSTORE_AVAILABLE and not _truststore_injected:
                truststore.inject_into_ssl()
                _truststore_injected = True
            self._session = requests.Session()
            self._session.headers["Authorization"] = f"Token {self.token}"
            self._session.headers["Accept"] = "application/json"
            # requests.verify must be bool or path to CA bundle, not SSLContext
            self._session.verify = self.verify_ssl
        return self._session

    def _request(self, url: str, params: Optional[dict] = None) -> requests.Response:
        """GET url (absolute or path); params only used when url is a path."""
        s = self._session_for_request()
        if url.startswith("http://") or url.startswith("https://"):
            full_url = url
            req_params = None
        else:
            full_url = urljoin(self.base_url + "/", url.lstrip("/"))
            req_params = params or {}
        return s.get(full_url, params=req_params, timeout=self.timeout, verify=self.verify_ssl)

    def _get(self, path: str, params: Optional[dict] = None) -> requests.Response:
        return self._request(path, params)

    def _paginate(self, path: str, params: Optional[dict] = None) -> list:
        params = dict(params or {})
        params.setdefault("limit", 100)
        url = urljoin(self.base_url + "/", path.lstrip("/"))
        out = []
        while url:
            r = self._request(url, params)
            params = {}  # next page URL carries query string
            r.raise_for_status()
            data = r.json()
            results = data.get("results", []) if isinstance(data, dict) else []
            if isinstance(results, list):
                out.extend(results)
            url = data.get("next") if isinstance(data, dict) else None
        return out

    def test_connection(self) -> tuple[bool, str]:
        """Returns (success, message). Message must not contain token."""
        try:
            r = self._get("/api/")
            if r.status_code == 200:
                return True, "Connection successful."
            return False, f"HTTP {r.status_code}: {r.text[:200] if r.text else 'No body'}"
        except requests.exceptions.SSLError as e:
            return False, f"SSL error: {str(e)[:200]}"
        except requests.exceptions.Timeout:
            return False, "Request timed out."
        except requests.exceptions.RequestException as e:
            return False, f"Request failed: {str(e)[:200]}"
        except Exception as e:
            logger.exception("Test connection failed")
            return False, str(e)[:200]

    def detect_power_port_endpoint(self, sample_device_type_id: int) -> tuple[bool, str]:
        """Try A, B, C in order. Returns (ok, error_message)."""
        for variant, path, param in self.POWER_PORT_CANDIDATES:
            try:
                if param:
                    full_path = path
                    params = {param: sample_device_type_id}
                    r = self._get(full_path, params)
                else:
                    full_path = path.format(id=sample_device_type_id)
                    r = self._get(full_path)
                if r.status_code == 200:
                    self._power_port_endpoint = (variant, path, param)
                    logger.info("Using power port endpoint variant: %s", variant)
                    return True, ""
            except Exception as e:
                logger.debug("Endpoint %s failed: %s", variant, e)
                continue
        return False, "Power port endpoint not found; check NetBox version/API."

    def get_device_types(self) -> list[dict]:
        """Paginate and return all device types."""
        raw = self._paginate(self.DEVICE_TYPES_PATH)
        return raw

    def get_all_power_port_templates(self) -> list[dict]:
        """Fetch all power port templates in bulk (paginated). Uses list endpoint, not per-device-type."""
        if self._power_port_endpoint is None:
            return []
        # Use the list endpoint (same for device_type_id and device_type variants); nested has no "all" list
        variant, path, _ = self._power_port_endpoint
        if variant == "nested":
            path = "/api/dcim/power-port-templates/"
        return self._paginate(path, {})

    def get_power_ports_by_device_type_id(self, device_types: list[dict]) -> dict:
        """Fetch all power port templates once, group by device_type id. Keys are device type ids."""
        templates = self.get_all_power_port_templates()
        power_ports_by_dt_id: dict = {}
        for t in templates:
            dt = t.get("device_type")
            if dt is None:
                continue
            dt_id = dt.get("id") if isinstance(dt, dict) else dt
            if dt_id is not None:
                power_ports_by_dt_id.setdefault(dt_id, []).append(t)
        dt_ids = {dt.get("id") for dt in device_types if dt.get("id") is not None}
        for dt_id in dt_ids:
            power_ports_by_dt_id.setdefault(dt_id, [])
        return power_ports_by_dt_id

    def get_power_ports_for_device_type(self, device_type_id: int) -> list[dict]:
        """Return power port templates for one device type. Uses detected endpoint."""
        if self._power_port_endpoint is None:
            return []
        variant, path, param = self._power_port_endpoint
        if param:
            results = self._paginate(path, {param: device_type_id})
        else:
            full_path = path.format(id=device_type_id)
            results = self._paginate(full_path)
        return results


# -----------------------------------------------------------------------------
# CacheManager
# -----------------------------------------------------------------------------
def _cache_dir() -> Path:
    """App data directory for persistent cache (stays with the app / user)."""
    path = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    dir_path = path / SETTINGS_ORG / "cache"
    dir_path.mkdir(parents=True, exist_ok=True)
    return dir_path


def _url_to_cache_filename(base_url: str) -> str:
    """Safe filename from base URL (no token)."""
    h = hashlib.sha256(base_url.rstrip("/").encode("utf-8")).hexdigest()[:24]
    return f"cache_{h}.json"


class CacheManager:
    """In-memory cache keyed by base_url + token hash. TTL in minutes. Can persist to disk."""

    def __init__(self, ttl_minutes: int = 15):
        self.ttl_minutes = ttl_minutes
        self._cache: dict = {}  # key -> { "device_types": [], "power_ports": { dt_id: [] }, "endpoint": str, "ts": float }
        self._key: Optional[str] = None

    def _token_hash(self, token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]

    def cache_key(self, base_url: str, token: str) -> str:
        base_url = base_url.rstrip("/")
        return f"{base_url}|{self._token_hash(token)}"

    def get(self, key: str) -> Optional[dict]:
        if key not in self._cache:
            return None
        entry = self._cache[key]
        if self.ttl_minutes <= 0:
            return entry
        age_minutes = (time.time() - entry["ts"]) / 60
        if age_minutes > self.ttl_minutes:
            del self._cache[key]
            return None
        return entry

    def get_ignore_ttl(self, key: str) -> Optional[dict]:
        """Get cache entry without expiring on TTL (for incremental sync)."""
        return self._cache.get(key)

    def set(self, key: str, device_types: list, power_ports_by_dt_id: dict, endpoint_signature: str = "") -> None:
        self._cache[key] = {
            "device_types": device_types,
            "power_ports": power_ports_by_dt_id,
            "endpoint": endpoint_signature,
            "ts": time.time(),
        }
        self._key = key

    def clear_key(self, key: str) -> None:
        self._cache.pop(key, None)
        if self._key == key:
            self._key = None

    def clear_all(self) -> None:
        self._cache.clear()
        self._key = None

    def stats_for_key(self, key: str) -> dict:
        """Returns device_types_count, power_ports_count, last_fetch_time."""
        entry = self.get(key)
        if not entry:
            return {"device_types_count": 0, "power_ports_count": 0, "last_fetch_time": None}
        dts = entry.get("device_types", [])
        pp = entry.get("power_ports", {})
        total_pp = sum(len(v) for v in pp.values())
        return {
            "device_types_count": len(dts),
            "power_ports_count": total_pp,
            "last_fetch_time": entry.get("ts"),
        }

    def save_to_disk(self, key: str) -> None:
        """Persist cache entry to disk (key = base_url|token_hash; filename from base_url only)."""
        entry = self._cache.get(key)
        if not entry:
            return
        base_url = key.split("|")[0] if "|" in key else key
        path = _cache_dir() / _url_to_cache_filename(base_url)
        try:
            payload = {
                "device_types": entry.get("device_types", []),
                "power_ports": {str(k): v for k, v in entry.get("power_ports", {}).items()},
                "ts": entry.get("ts"),
                "endpoint": entry.get("endpoint", ""),
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=0)
        except Exception as e:
            logger.warning("Could not save cache to disk: %s", e)

    def load_from_disk(self, base_url: str) -> Optional[dict]:
        """Load cache from disk for this base_url. Returns same shape as get() or None."""
        base_url = base_url.rstrip("/")
        path = _cache_dir() / _url_to_cache_filename(base_url)
        if not path.exists():
            return None
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            power_ports = data.get("power_ports", {})
            # Restore integer keys
            power_ports_by_id = {}
            for k, v in power_ports.items():
                try:
                    power_ports_by_id[int(k)] = v
                except (TypeError, ValueError):
                    power_ports_by_id[k] = v
            return {
                "device_types": data.get("device_types", []),
                "power_ports": power_ports_by_id,
                "ts": data.get("ts"),
                "endpoint": data.get("endpoint", ""),
            }
        except Exception as e:
            logger.warning("Could not load cache from disk: %s", e)
            return None

    def delete_disk_cache(self, base_url: str) -> None:
        """Remove persisted cache file for this base_url."""
        base_url = base_url.rstrip("/")
        path = _cache_dir() / _url_to_cache_filename(base_url)
        try:
            if path.exists():
                path.unlink()
        except Exception as e:
            logger.warning("Could not delete cache file: %s", e)


# -----------------------------------------------------------------------------
# CSV Export
# -----------------------------------------------------------------------------
CSV_HEADERS = [
    "Manufacturer",
    "Model Name",
    "Power Port",
    "Name of power port",
    "Type",
    "Maximum draw",
    "Allocated Draw",
    "Description",
]


def _norm(val: Any) -> str:
    if val is None or (isinstance(val, float) and (val != val)):  # NaN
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
    if t is None:
        return ""
    return _norm(t)


def _numeric(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def build_audit_rows(device_types: list[dict], power_ports_by_dt_id: dict) -> list[dict]:
    """One row per device type per power port; if zero ports, one row with blank power port cols."""
    rows = []
    for dt in device_types:
        dt_id = dt.get("id")
        manufacturer = _manufacturer_from_dt(dt)
        model = _norm(dt.get("model"))
        pp_list = power_ports_by_dt_id.get(dt_id, [])
        count_pp = len(pp_list)

        if not pp_list:
            rows.append({
                "Manufacturer": manufacturer,
                "Model Name": model,
                "Power Port": "",
                "Name of power port": "",
                "Type": "",
                "Maximum draw": "",
                "Allocated Draw": "",
                "Description": "",
            })
            continue

        for idx, pp in enumerate(pp_list, start=1):
            max_draw = _numeric(pp.get("maximum_draw"))
            alloc_draw = _numeric(pp.get("allocated_draw"))
            power_port_label = f"{idx} of {count_pp}" if count_pp > 1 else "1 of 1"

            rows.append({
                "Manufacturer": manufacturer,
                "Model Name": model,
                "Power Port": power_port_label,
                "Name of power port": _norm(pp.get("name")),
                "Type": _power_port_type_value(pp),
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


def _build_audit_rows_with_ids(
    device_types: list[dict], power_ports_by_dt_id: dict
) -> tuple[list[dict], list[tuple[int, Optional[int]]]]:
    """Same as build_audit_rows but also returns list of (dt_id, pp_template_id) per row for JSONL metadata."""
    rows = []
    meta: list[tuple[int, Optional[int]]] = []
    for dt in device_types:
        dt_id = dt.get("id")
        if dt_id is None:
            continue
        manufacturer = _manufacturer_from_dt(dt)
        model = _norm(dt.get("model"))
        pp_list = power_ports_by_dt_id.get(dt_id, [])
        count_pp = len(pp_list)
        if not pp_list:
            rows.append({
                "Manufacturer": manufacturer, "Model Name": model, "Power Port": "",
                "Name of power port": "", "Type": "", "Maximum draw": "", "Allocated Draw": "", "Description": "",
            })
            meta.append((dt_id, None))
            continue
        for idx, pp in enumerate(pp_list, start=1):
            max_draw = _numeric(pp.get("maximum_draw"))
            alloc_draw = _numeric(pp.get("allocated_draw"))
            power_port_label = f"{idx} of {count_pp}" if count_pp > 1 else "1 of 1"
            pp_id = pp.get("id") if isinstance(pp.get("id"), int) else None
            rows.append({
                "Manufacturer": manufacturer, "Model Name": model, "Power Port": power_port_label,
                "Name of power port": _norm(pp.get("name")), "Type": _power_port_type_value(pp),
                "Maximum draw": str(int(max_draw)) if max_draw is not None else "",
                "Allocated Draw": str(int(alloc_draw)) if alloc_draw is not None else "",
                "Description": _norm(pp.get("description")),
            })
            meta.append((dt_id, pp_id))
    return rows, meta


def write_jsonl_rows(
    path: Path,
    rows: list[dict],
    meta: list[tuple[int, Optional[int]]],
    base_url: str,
    cache_used: bool,
    endpoint_variant: str,
) -> None:
    """Stream audit rows as newline-delimited JSON; one object per line with CSV keys + metadata. No token."""
    exported_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    base_url_safe = (base_url or "").rstrip("/")
    with open(path, "w", encoding="utf-8") as f:
        for i, row in enumerate(rows):
            dt_id, pp_id = meta[i] if i < len(meta) else (0, None)
            obj = dict(row)
            obj["_export_type"] = "power_port_audit_row"
            obj["_exported_at"] = exported_at
            obj["_netbox_base_url"] = base_url_safe
            obj["_netbox_device_type_id"] = dt_id
            obj["_netbox_power_port_template_id"] = pp_id
            obj["_cache_used"] = cache_used
            obj["_endpoint_variant"] = endpoint_variant
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def write_jsonl_device_types_raw(path: Path, device_types: list[dict], base_url: str) -> None:
    """Stream raw NetBox device type objects as JSONL; each line is wrapper with device_type = exact raw object."""
    exported_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    base_url_safe = (base_url or "").rstrip("/")
    with open(path, "w", encoding="utf-8") as f:
        for dt in device_types:
            obj = {
                "_export_type": "netbox_device_type_raw",
                "_exported_at": exported_at,
                "_netbox_base_url": base_url_safe,
                "device_type": dt,
            }
            f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")


def validate_export_outputs(
    csv_path: Path,
    jsonl_path: Path,
    raw_jsonl_path: Path,
    expected_row_count: int,
    expected_device_type_count: int,
) -> tuple[bool, str]:
    """
    Validate export files: JSONL line counts match, first few lines valid JSON.
    Returns (ok, message). Logs details and returns False on any failure.
    """
    errors = []
    try:
        with open(csv_path, encoding="utf-8") as f:
            csv_count = sum(1 for _ in f)
        csv_lines = (csv_count - 1) if csv_count >= 1 else 0  # subtract header
        if csv_lines != expected_row_count:
            errors.append(f"CSV row count {csv_lines} != expected {expected_row_count}")
    except Exception as e:
        errors.append(f"CSV read: {e}")
        logger.warning("Validation CSV read: %s", e)
    try:
        with open(jsonl_path, encoding="utf-8") as f:
            jsonl_lines = f.readlines()
        if len(jsonl_lines) != expected_row_count:
            errors.append(f"Audit JSONL line count {len(jsonl_lines)} != expected {expected_row_count}")
        for idx, line in enumerate(jsonl_lines[:3]):
            line = line.strip()
            if not line:
                continue
            try:
                json.loads(line)
            except json.JSONDecodeError as e:
                errors.append(f"Audit JSONL line {idx + 1} invalid JSON: {e}")
                logger.warning("Validation audit JSONL line %s: %s", idx + 1, e)
    except Exception as e:
        errors.append(f"Audit JSONL read: {e}")
        logger.warning("Validation audit JSONL: %s", e)
    try:
        with open(raw_jsonl_path, encoding="utf-8") as f:
            raw_lines = f.readlines()
        if len(raw_lines) != expected_device_type_count:
            errors.append(f"Raw device types JSONL line count {len(raw_lines)} != expected {expected_device_type_count}")
        for idx, line in enumerate(raw_lines[:3]):
            line = line.strip()
            if not line:
                continue
            try:
                json.loads(line)
            except json.JSONDecodeError as e:
                errors.append(f"Raw JSONL line {idx + 1} invalid JSON: {e}")
                logger.warning("Validation raw JSONL line %s: %s", idx + 1, e)
    except Exception as e:
        errors.append(f"Raw JSONL read: {e}")
        logger.warning("Validation raw JSONL: %s", e)
    if errors:
        return False, "; ".join(errors)
    return True, ""


# -----------------------------------------------------------------------------
# Incremental Sync Worker (background, does not clear cache)
# -----------------------------------------------------------------------------
class IncrementalSyncWorker(QThread):
    """Fetches device types from NetBox, compares with cache by last_updated, only fetches power ports for new/changed."""

    finished_success = Signal(float)  # last_sync_ts
    finished_error = Signal(str)
    progress = Signal(str)  # status text e.g. "Checking 50/200 device types..."

    def __init__(
        self,
        client: NetBoxClient,
        cache: CacheManager,
        cache_key: str,
        persist_callback: Any,  # callable that persists cache to disk
    ):
        super().__init__()
        self.client = client
        self.cache = cache
        self.cache_key = cache_key
        self.persist_callback = persist_callback
        self._delay_seconds = 0.15  # slow sync: small delay between device type checks

    def run(self) -> None:
        try:
            self.progress.emit("Fetching device types from NetBox...")
            device_types_api = self.client.get_device_types()
            if not device_types_api:
                self.finished_success.emit(time.time())
                return
            total = len(device_types_api)
            self.progress.emit(f"Found {total} device types. Fetching power port templates...")
            ok, err = self.client.detect_power_port_endpoint(device_types_api[0]["id"])
            if not ok:
                self.finished_error.emit(err)
                return
            endpoint_sig = self.client._power_port_endpoint[0] if self.client._power_port_endpoint else ""
            power_ports_by_dt_id = self.client.get_power_ports_by_device_type_id(device_types_api)

            ts = time.time()
            self.cache.set(self.cache_key, device_types_api, power_ports_by_dt_id, endpoint_sig)
            if callable(self.persist_callback):
                self.persist_callback()
            self.progress.emit(f"Sync complete. {len(device_types_api)} device types.")
            self.finished_success.emit(ts)
        except requests.exceptions.RequestException as e:
            logger.exception("Incremental sync request failed")
            self.finished_error.emit(f"Sync failed: {str(e)[:200]}")
        except Exception as e:
            logger.exception("Incremental sync failed")
            self.finished_error.emit(str(e)[:200])


# -----------------------------------------------------------------------------
# Audit Worker (background thread)
# -----------------------------------------------------------------------------
class AuditWorker(QThread):
    finished_success = Signal(object)  # dict: csv_path, jsonl_path, raw_jsonl_path, device_types_list_jsonl_path, power_port_templates_list_jsonl_path, validation_warning
    finished_error = Signal(str)
    progress = Signal(int, int)  # current, total

    def __init__(
        self,
        client: NetBoxClient,
        cache: CacheManager,
        cache_key: Optional[str],
        cache_enabled: bool,
        csv_path: Path,
        base_url: str,
        token: str = "",
        verify_ssl: bool = True,
    ):
        super().__init__()
        self.client = client
        self.cache = cache
        self.cache_key = cache_key
        self.cache_enabled = cache_enabled
        self.csv_path = csv_path
        self.base_url = base_url or ""
        self.token = token or ""
        self.verify_ssl = verify_ssl

    def run(self) -> None:
        try:
            device_types = []
            power_ports_by_dt_id = {}
            endpoint_sig = ""
            cache_used = False

            if self.cache_enabled and self.cache_key:
                entry = self.cache.get(self.cache_key)
                if entry:
                    device_types = entry.get("device_types", [])
                    power_ports_by_dt_id = entry.get("power_ports", {})
                    endpoint_sig = entry.get("endpoint", "")
                    cache_used = True

            if not device_types:
                self.progress.emit(0, 2)
                device_types = self.client.get_device_types()
                if not device_types:
                    self.finished_error.emit("No device types returned from NetBox.")
                    return
                self.progress.emit(1, 2)
                ok, err = self.client.detect_power_port_endpoint(device_types[0]["id"])
                if not ok:
                    self.finished_error.emit(err)
                    return
                endpoint_sig = self.client._power_port_endpoint[0] if self.client._power_port_endpoint else ""
                power_ports_by_dt_id = self.client.get_power_ports_by_device_type_id(device_types)
                self.progress.emit(2, 2)
                if self.cache_enabled and self.cache_key:
                    self.cache.set(self.cache_key, device_types, power_ports_by_dt_id, endpoint_sig)
                    if getattr(self.cache, "save_to_disk", None):
                        self.cache.save_to_disk(self.cache_key)
            else:
                self.progress.emit(len(device_types), len(device_types))

            rows, meta = _build_audit_rows_with_ids(device_types, power_ports_by_dt_id)
            csv_ok, jsonl_ok, raw_ok = False, False, False
            jsonl_path = self.csv_path.with_suffix(".jsonl")
            raw_jsonl_path = self.csv_path.parent / (self.csv_path.stem + ".device_types.raw.jsonl")
            validation_warning: Optional[str] = None

            try:
                write_csv(rows, self.csv_path)
                csv_ok = True
            except Exception as e:
                logger.exception("CSV write failed")
                self.finished_error.emit(f"CSV write failed: {e}")
                return

            try:
                write_jsonl_rows(
                    jsonl_path, rows, meta, self.base_url, cache_used, endpoint_sig or ""
                )
                jsonl_ok = True
            except Exception as e:
                logger.exception("Audit JSONL write failed: %s", e)

            try:
                write_jsonl_device_types_raw(raw_jsonl_path, device_types, self.base_url)
                raw_ok = True
            except Exception as e:
                logger.exception("Raw device types JSONL write failed: %s", e)

            # List-API raw JSONL (device_types.jsonl, power_port_templates.jsonl) for peer engineering
            dt_list_path: Optional[Path] = None
            ppt_list_path: Optional[Path] = None
            if self.base_url and self.token:
                try:
                    dt_list_path = export_device_types_jsonl(
                        self.base_url,
                        self.token,
                        output_dir=self.csv_path.parent,
                        verify_ssl=self.verify_ssl,
                    )
                except Exception as e:
                    logger.exception("device_types.jsonl (list API) export failed: %s", e)
                try:
                    ppt_list_path = export_power_port_templates_jsonl(
                        self.base_url,
                        self.token,
                        output_dir=self.csv_path.parent,
                        verify_ssl=self.verify_ssl,
                    )
                except Exception as e:
                    logger.exception("power_port_templates.jsonl (list API) export failed: %s", e)

            if not jsonl_ok or not raw_ok:
                parts = []
                if csv_ok:
                    parts.append("CSV succeeded")
                if jsonl_ok:
                    parts.append("audit JSONL succeeded")
                if raw_ok:
                    parts.append("raw device types JSONL succeeded")
                failed = []
                if not csv_ok:
                    failed.append("CSV")
                if not jsonl_ok:
                    failed.append("audit JSONL")
                if not raw_ok:
                    failed.append("raw device types JSONL")
                self.finished_success.emit({
                    "csv_path": str(self.csv_path) if csv_ok else None,
                    "jsonl_path": str(jsonl_path) if jsonl_ok else None,
                    "raw_jsonl_path": str(raw_jsonl_path) if raw_ok else None,
                    "device_types_list_jsonl_path": str(dt_list_path) if dt_list_path else None,
                    "power_port_templates_list_jsonl_path": str(ppt_list_path) if ppt_list_path else None,
                    "validation_warning": None,
                    "partial_failure": f"Partial export: {'; '.join(failed)} failed. Succeeded: {', '.join(parts)}.",
                })
                return

            ok, msg = validate_export_outputs(
                self.csv_path, jsonl_path, raw_jsonl_path, len(rows), len(device_types)
            )
            if not ok:
                validation_warning = msg
                logger.warning("Export validation: %s", msg)

            self.finished_success.emit({
                "csv_path": str(self.csv_path),
                "jsonl_path": str(jsonl_path),
                "raw_jsonl_path": str(raw_jsonl_path),
                "device_types_list_jsonl_path": str(dt_list_path) if dt_list_path else None,
                "power_port_templates_list_jsonl_path": str(ppt_list_path) if ppt_list_path else None,
                "validation_warning": validation_warning,
                "partial_failure": None,
            })
        except requests.exceptions.RequestException as e:
            logger.exception("Audit request failed")
            self.finished_error.emit(f"Request failed: {str(e)[:200]}")
        except Exception as e:
            logger.exception("Audit failed")
            self.finished_error.emit(str(e)[:200])


# -----------------------------------------------------------------------------
# Settings Dialog
# -----------------------------------------------------------------------------
class SettingsDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        self.cache: Optional[CacheManager] = None
        self._token_from_keyring: Optional[str] = None

        layout = QVBoxLayout(self)

        # Connection
        conn_group = QGroupBox("NetBox connection")
        conn_layout = QFormLayout(conn_group)
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://netbox.example.com")
        conn_layout.addRow("NetBox URL:", self.url_edit)
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("API token (stored securely)")
        conn_layout.addRow("API Token:", self.token_edit)
        self.verify_ssl_cb = QCheckBox("Verify SSL certificates")
        self.verify_ssl_cb.setChecked(True)
        conn_layout.addRow(self.verify_ssl_cb)
        self.use_truststore_cb = QCheckBox("Use system trust store")
        self.use_truststore_cb.setChecked(True)
        conn_layout.addRow(self.use_truststore_cb)
        test_btn = QPushButton("Test Connection")
        test_btn.clicked.connect(self._on_test_connection)
        conn_layout.addRow(test_btn)
        layout.addWidget(conn_group)

        # Cache
        cache_group = QGroupBox("Cache")
        cache_layout = QFormLayout(cache_group)
        self.cache_enabled_cb = QCheckBox("Cache enabled")
        self.cache_enabled_cb.setChecked(True)
        cache_layout.addRow(self.cache_enabled_cb)
        self.cache_ttl_spin = QSpinBox()
        self.cache_ttl_spin.setRange(1, 1440)
        self.cache_ttl_spin.setValue(15)
        self.cache_ttl_spin.setSuffix(" min")
        cache_layout.addRow("TTL (minutes):", self.cache_ttl_spin)
        clear_btn = QPushButton("Clear Cache")
        clear_btn.clicked.connect(self._on_clear_cache)
        cache_layout.addRow(clear_btn)
        self.stat_dt_label = QLabel("Device Types cached: 0")
        self.stat_pp_label = QLabel("Power Ports cached: 0")
        self.stat_last_label = QLabel("Last fetch: Never")
        self.stat_sites_label = QLabel("Sites cached: N/A")
        cache_layout.addRow(self.stat_dt_label)
        cache_layout.addRow(self.stat_pp_label)
        cache_layout.addRow(self.stat_last_label)
        cache_layout.addRow(self.stat_sites_label)
        layout.addWidget(cache_group)

        # Buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._load_settings()
        self._refresh_cache_stats()

    def set_cache_manager(self, cache: CacheManager) -> None:
        self.cache = cache
        self._refresh_cache_stats()

    def _load_settings(self) -> None:
        self.url_edit.setText(self.settings.value(SETTINGS_URL, "", type=str))
        self.verify_ssl_cb.setChecked(self.settings.value(SETTINGS_VERIFY_SSL, True, type=bool))
        self.use_truststore_cb.setChecked(self.settings.value(SETTINGS_USE_TRUSTSTORE, True, type=bool))
        self.cache_enabled_cb.setChecked(self.settings.value(SETTINGS_CACHE_ENABLED, True, type=bool))
        self.cache_ttl_spin.setValue(self.settings.value(SETTINGS_CACHE_TTL, 15, type=int))
        url = self.url_edit.text().strip()
        if url and KEYRING_AVAILABLE:
            try:
                token = keyring.get_password(KEYRING_SERVICE, url or KEYRING_KEY)
                if token:
                    self.token_edit.setText(token)
                    self._token_from_keyring = token
            except Exception:
                pass

    def _save(self) -> None:
        url = self.url_edit.text().strip()
        token = self.token_edit.text().strip()
        self.settings.setValue(SETTINGS_URL, url)
        self.settings.setValue(SETTINGS_VERIFY_SSL, self.verify_ssl_cb.isChecked())
        self.settings.setValue(SETTINGS_USE_TRUSTSTORE, self.use_truststore_cb.isChecked())
        self.settings.setValue(SETTINGS_CACHE_ENABLED, self.cache_enabled_cb.isChecked())
        self.settings.setValue(SETTINGS_CACHE_TTL, self.cache_ttl_spin.value())
        if token:
            if KEYRING_AVAILABLE:
                try:
                    keyring.set_password(KEYRING_SERVICE, url or KEYRING_KEY, token)
                except Exception as e:
                    logger.warning("Keyring set failed: %s", e)
            else:
                QMessageBox.warning(
                    self,
                    "Token not persisted",
                    "Keyring is not available. Token will only be kept in memory for this session.",
                )
        self.accept()

    def _refresh_cache_stats(self) -> None:
        if not self.cache or not self.url_edit.text().strip():
            self.stat_dt_label.setText("Device Types cached: 0")
            self.stat_pp_label.setText("Power Ports cached: 0")
            self.stat_last_label.setText("Last fetch: Never")
            self.stat_sites_label.setText("Sites cached: N/A")
            return
        token = self.token_edit.text().strip() or self._token_from_keyring or ""
        base_url = self.url_edit.text().strip().rstrip("/")
        key = self.cache.cache_key(base_url, token)
        st = self.cache.stats_for_key(key)
        self.stat_dt_label.setText(f"Device Types cached: {st['device_types_count']}")
        self.stat_pp_label.setText(f"Power Ports cached: {st['power_ports_count']}")
        if st["last_fetch_time"]:
            ts = datetime.datetime.fromtimestamp(st["last_fetch_time"]).strftime("%Y-%m-%d %H:%M:%S")
            self.stat_last_label.setText(f"Last fetch: {ts}")
        else:
            self.stat_last_label.setText("Last fetch: Never")
        self.stat_sites_label.setText("Sites cached: N/A")

    def _on_test_connection(self) -> None:
        url = self.url_edit.text().strip()
        token = self.token_edit.text().strip()
        if not url:
            QMessageBox.warning(self, "Settings", "Enter NetBox URL.")
            return
        if not token:
            QMessageBox.warning(self, "Settings", "Enter API token.")
            return
        if url.startswith("http://"):
            QMessageBox.warning(self, "Insecure URL", "NetBox URL uses HTTP (not encrypted). Consider using HTTPS.")
        verify = self.verify_ssl_cb.isChecked()
        use_ts = self.use_truststore_cb.isChecked()
        client = NetBoxClient(url, token, verify_ssl=verify, use_truststore=use_ts)
        ok, msg = client.test_connection()
        if ok:
            QMessageBox.information(self, "Connection", msg)
        else:
            QMessageBox.critical(self, "Connection failed", msg)

    def _on_clear_cache(self) -> None:
        if self.cache:
            self.cache.clear_all()
            url = self.url_edit.text().strip().rstrip("/")
            if url:
                self.cache.delete_disk_cache(url)
        self._refresh_cache_stats()
        QMessageBox.information(self, "Cache", "Cache cleared (memory and disk).")

    def get_url(self) -> str:
        return self.url_edit.text().strip()

    def get_token(self) -> str:
        return self.token_edit.text().strip()

    def get_verify_ssl(self) -> bool:
        return self.verify_ssl_cb.isChecked()

    def get_use_truststore(self) -> bool:
        return self.use_truststore_cb.isChecked()

    def get_cache_enabled(self) -> bool:
        return self.cache_enabled_cb.isChecked()

    def get_cache_ttl(self) -> int:
        return self.cache_ttl_spin.value()


# -----------------------------------------------------------------------------
# Main Window
# -----------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NetBox Power Port Audit")
        self.settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        self.cache = CacheManager(ttl_minutes=self.settings.value(SETTINGS_CACHE_TTL, 15, type=int))
        self._worker: Optional[AuditWorker] = None
        self._sync_worker: Optional[IncrementalSyncWorker] = None

        central = QWidget()
        layout = QVBoxLayout(central)

        # Sync status row: green/amber/gray dot + "Last sync: ..."
        self.sync_status_row = QWidget()
        sync_row_layout = QVBoxLayout(self.sync_status_row)
        sync_row_layout.setContentsMargins(0, 0, 0, 0)
        sync_hlay = QHBoxLayout()
        sync_hlay.setContentsMargins(0, 2, 0, 2)
        self.sync_indicator = QLabel()
        self.sync_indicator.setFixedSize(14, 14)
        self.sync_indicator.setStyleSheet("background-color: #888; border-radius: 7px;")
        self.sync_status_label = QLabel("Last sync: Never")
        self.sync_status_label.setStyleSheet("color: #555;")
        sync_hlay.addWidget(self.sync_indicator)
        sync_hlay.addWidget(self.sync_status_label, 1)
        sync_row_layout.addLayout(sync_hlay)
        layout.addWidget(self.sync_status_row)

        self.audit_btn = QPushButton("Audit Device Type Power Ports")
        self.audit_btn.clicked.connect(self._start_audit)
        layout.addWidget(self.audit_btn)

        self.sync_btn = QPushButton("Sync with NetBox")
        self.sync_btn.clicked.connect(self._start_sync)
        layout.addWidget(self.sync_btn)

        self.status_label = QLabel("Idle")
        layout.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)
        self.setCentralWidget(central)

        menu = self.menuBar()
        file_menu = menu.addMenu("File")
        file_menu.addAction("Settings", self._open_settings)
        help_menu = menu.addMenu("Help")
        help_menu.addAction("About", self._about)

        self._refresh_sync_status_from_settings()

    def _set_sync_indicator_synced(self, last_sync_ts: Optional[float] = None) -> None:
        self.sync_indicator.setStyleSheet("background-color: #22c55e; border-radius: 7px;")
        self.sync_status_label.setStyleSheet("color: #166534;")
        if last_sync_ts:
            ts = datetime.datetime.fromtimestamp(last_sync_ts).strftime("%Y-%m-%d %H:%M:%S")
            self.sync_status_label.setText(f"Last sync: {ts}")
        else:
            self.sync_status_label.setText("NetBox synced")

    def _set_sync_indicator_syncing(self, msg: str = "Syncing...") -> None:
        self.sync_indicator.setStyleSheet("background-color: #eab308; border-radius: 7px;")
        self.sync_status_label.setStyleSheet("color: #854d0e;")
        self.sync_status_label.setText(msg)

    def _set_sync_indicator_never(self) -> None:
        self.sync_indicator.setStyleSheet("background-color: #888; border-radius: 7px;")
        self.sync_status_label.setStyleSheet("color: #555;")
        self.sync_status_label.setText("Last sync: Never")

    def _refresh_sync_status_from_settings(self) -> None:
        ts = self.settings.value(SETTINGS_LAST_SYNC_TIME, None)
        if ts is not None:
            try:
                self._set_sync_indicator_synced(float(ts))
                return
            except (TypeError, ValueError):
                pass
        self._set_sync_indicator_never()

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self)
        dlg.set_cache_manager(self.cache)
        dlg.exec()

    def _about(self) -> None:
        QMessageBox.about(
            self,
            "About",
            "NetBox Power Port Audit\n\n"
            "Read-only audit of device types and power ports. Exports to CSV and JSONL:\n"
            "• CSV: power port audit rows\n"
            "• Audit JSONL: same rows with metadata\n"
            "• Raw device types JSONL: full NetBox device type objects (all fields)\n"
            "• device_types.jsonl: list-API raw export (paginated, with metadata)\n"
            "• power_port_templates.jsonl: list-API raw export (paginated, with metadata).",
        )

    def _start_audit(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save CSV",
            "",
            "CSV (*.csv);;All Files (*)",
        )
        if not path:
            return
        csv_path = Path(path)
        url = self.settings.value(SETTINGS_URL, "", type=str)
        token = ""
        if KEYRING_AVAILABLE and url:
            try:
                token = keyring.get_password(KEYRING_SERVICE, url or KEYRING_KEY) or ""
            except Exception:
                pass
        if not token:
            dlg = SettingsDialog(self)
            dlg.set_cache_manager(self.cache)
            dlg.url_edit.setText(url)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                token = dlg.get_token()
                url = dlg.get_url()
            else:
                return
            if not token or not url:
                QMessageBox.warning(self, "Audit", "Configure NetBox URL and API token in Settings.")
                return
        else:
            url = self.settings.value(SETTINGS_URL, "", type=str)
        if not url:
            QMessageBox.warning(self, "Audit", "Set NetBox URL in Settings.")
            return
        if url.startswith("http://"):
            QMessageBox.warning(self, "Insecure URL", "NetBox URL uses HTTP (not encrypted).")
        verify = self.settings.value(SETTINGS_VERIFY_SSL, True, type=bool)
        use_ts = self.settings.value(SETTINGS_USE_TRUSTSTORE, True, type=bool)
        cache_enabled = self.settings.value(SETTINGS_CACHE_ENABLED, True, type=bool)
        self.cache.ttl_minutes = self.settings.value(SETTINGS_CACHE_TTL, 15, type=int)
        client = NetBoxClient(url, token, verify_ssl=verify, use_truststore=use_ts)
        cache_key = self.cache.cache_key(url, token) if cache_enabled else None
        if cache_enabled and cache_key and not self.cache.get(cache_key):
            loaded = self.cache.load_from_disk(url)
            if loaded:
                self.cache.set(cache_key, loaded["device_types"], loaded["power_ports"], loaded.get("endpoint", ""))
                self.cache._cache[cache_key]["ts"] = loaded.get("ts") or time.time()
        self._audit_cache_key = cache_key  # so we can persist and update sync status on success
        self._worker = AuditWorker(
            client,
            self.cache,
            cache_key,
            cache_enabled,
            csv_path,
            base_url=url,
            token=token,
            verify_ssl=verify,
        )
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_success.connect(self._on_success)
        self._worker.finished_error.connect(self._on_error)
        self.audit_btn.setEnabled(False)
        self.status_label.setText("Running")
        self.progress_bar.setValue(0)
        self._worker.start()

    def _on_progress(self, current: int, total: int) -> None:
        if total:
            self.progress_bar.setValue(int(100 * current / total))

    def _on_success(self, result: object) -> None:
        self.audit_btn.setEnabled(True)
        self.status_label.setText("Done")
        self.progress_bar.setValue(100)
        if getattr(self, "_audit_cache_key", None):
            self.cache.save_to_disk(self._audit_cache_key)
            self.settings.setValue(SETTINGS_LAST_SYNC_TIME, time.time())
            self._set_sync_indicator_synced(time.time())
        if not isinstance(result, dict):
            QMessageBox.information(self, "Audit complete", str(result))
            return
        csv_path = result.get("csv_path")
        jsonl_path = result.get("jsonl_path")
        raw_jsonl_path = result.get("raw_jsonl_path")
        dt_list_path = result.get("device_types_list_jsonl_path")
        ppt_list_path = result.get("power_port_templates_list_jsonl_path")
        partial = result.get("partial_failure")
        validation_warning = result.get("validation_warning")
        lines = []
        if csv_path:
            lines.append(f"CSV: {csv_path}")
        if jsonl_path:
            lines.append(f"Audit JSONL: {jsonl_path}")
        if raw_jsonl_path:
            lines.append(f"Raw device types JSONL: {raw_jsonl_path}")
        if dt_list_path:
            lines.append(f"device_types.jsonl (list API): {dt_list_path}")
        if ppt_list_path:
            lines.append(f"power_port_templates.jsonl (list API): {ppt_list_path}")
        msg = "Generated files:\n\n" + "\n".join(lines) if lines else "No files written."
        if partial:
            msg += "\n\n" + partial
            QMessageBox.warning(self, "Audit complete (partial)", msg)
        else:
            QMessageBox.information(self, "Audit complete", msg)
        if validation_warning:
            QMessageBox.warning(
                self,
                "Export validation",
                f"Validation reported issues (see log for details):\n{validation_warning}",
            )

    def _on_error(self, msg: str) -> None:
        self.audit_btn.setEnabled(True)
        self.status_label.setText("Errors")
        self.progress_bar.setValue(100)
        QMessageBox.critical(self, "Audit failed", msg)

    def _start_sync(self) -> None:
        url = self.settings.value(SETTINGS_URL, "", type=str)
        token = ""
        if KEYRING_AVAILABLE and url:
            try:
                token = keyring.get_password(KEYRING_SERVICE, url or KEYRING_KEY) or ""
            except Exception:
                pass
        if not token:
            dlg = SettingsDialog(self)
            dlg.set_cache_manager(self.cache)
            dlg.url_edit.setText(url)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            token = dlg.get_token()
            url = dlg.get_url()
        if not token or not url:
            QMessageBox.warning(self, "Sync", "Configure NetBox URL and API token in Settings.")
            return
        if url.startswith("http://"):
            QMessageBox.warning(self, "Insecure URL", "NetBox URL uses HTTP (not encrypted).")
        verify = self.settings.value(SETTINGS_VERIFY_SSL, True, type=bool)
        use_ts = self.settings.value(SETTINGS_USE_TRUSTSTORE, True, type=bool)
        cache_enabled = self.settings.value(SETTINGS_CACHE_ENABLED, True, type=bool)
        self.cache.ttl_minutes = self.settings.value(SETTINGS_CACHE_TTL, 15, type=int)
        cache_key = self.cache.cache_key(url, token)
        if cache_enabled and not self.cache.get_ignore_ttl(cache_key):
            loaded = self.cache.load_from_disk(url)
            if loaded:
                self.cache.set(cache_key, loaded["device_types"], loaded["power_ports"], loaded.get("endpoint", ""))
                self.cache._cache[cache_key]["ts"] = loaded.get("ts") or time.time()
        client = NetBoxClient(url, token, verify_ssl=verify, use_truststore=use_ts)

        def persist():
            self.cache.save_to_disk(cache_key)

        self._sync_worker = IncrementalSyncWorker(client, self.cache, cache_key, persist)
        self._sync_worker.progress.connect(self._on_sync_progress)
        self._sync_worker.finished_success.connect(self._on_sync_success)
        self._sync_worker.finished_error.connect(self._on_sync_error)
        self.sync_btn.setEnabled(False)
        self._set_sync_indicator_syncing("Syncing...")
        self.status_label.setText("Syncing")
        self._sync_worker.start()

    def _on_sync_progress(self, msg: str) -> None:
        self._set_sync_indicator_syncing(msg)
        self.status_label.setText(msg[:50] + "..." if len(msg) > 50 else msg)

    def _on_sync_success(self, last_sync_ts: float) -> None:
        self.sync_btn.setEnabled(True)
        self.settings.setValue(SETTINGS_LAST_SYNC_TIME, last_sync_ts)
        self._set_sync_indicator_synced(last_sync_ts)
        self.status_label.setText("Idle")
        QMessageBox.information(self, "Sync complete", "NetBox is synced with the app. Cache saved.")

    def _on_sync_error(self, msg: str) -> None:
        self.sync_btn.setEnabled(True)
        self._set_sync_indicator_never()
        self.sync_status_label.setText("Last sync: Never")
        self.status_label.setText("Idle")
        QMessageBox.critical(self, "Sync failed", msg)


# -----------------------------------------------------------------------------
# Entrypoint
# -----------------------------------------------------------------------------
def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName(SETTINGS_APP)
    app.setOrganizationName(SETTINGS_ORG)
    win = MainWindow()
    win.resize(480, 160)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
