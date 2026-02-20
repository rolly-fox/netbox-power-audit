# NetBox Power Port Audit — Technical Summary

**Audience:** Senior infrastructure engineer  
**Codebase:** Single-file application `netbox_power_port_audit_app.py` (≈1020 lines) plus `requirements.txt`, launchers, and docs.

---

## 1. High-Level Purpose

### Problem
- Need a **read-only audit** of NetBox **device types** and their **power port templates** (PowerPortTemplate at the device-type level), not device instances or device-level power ports.
- Data must be exportable for reporting (e.g. power capacity planning, compliance) without modifying NetBox.

### Intended Workflow
1. User configures **NetBox URL** and **API token** in **File → Settings** (token stored via keyring when available).
2. **Sync with NetBox**: Fetches all device types and all power port templates in bulk; caches in memory and on disk; updates “Last sync” status.
3. **Audit Device Type Power Ports**: Uses cache if valid (or fetches then caches), builds CSV, prompts for save path, writes CSV, shows completion.
4. Optional: **Test Connection** in Settings; **Clear Cache** (memory + disk) in Settings.

### Expected Inputs
- **NetBox base URL** (e.g. `https://netbox.example.com`).
- **API token** (read-only token sufficient).
- **Save path** for CSV when running Audit (via Save File dialog).
- Settings: Verify SSL (default on), Use system trust store (default on), Cache enabled (default on), Cache TTL minutes (default 15).

### Expected Outputs
- **CSV file** at user-chosen path: one row per device type per power port (or one row per device type with blank power columns when the device type has zero power ports).
- **Persistent cache** in app data: `{AppData}/NetBoxPowerPortAudit/cache/cache_{sha256(url)}.json`.
- **UI state**: Sync status (Last sync time, green/amber/gray indicator), progress bar, status label (Idle/Running/Done/Errors).

---

## 2. Architecture Overview

### Main Script / Modules
- **Single module:** `netbox_power_port_audit_app.py`. No separate packages; all logic in one file with clear section comments.

### Component Responsibilities

| Component | Responsibility |
|-----------|----------------|
| **NetBoxClient** | HTTP client for NetBox REST API: session (Authorization header, SSL), pagination, endpoint detection for power-port-templates, `get_device_types()`, `get_all_power_port_templates()`, `get_power_ports_by_device_type_id()`, `get_power_ports_for_device_type()`, `test_connection()`. |
| **CacheManager** | In-memory cache keyed by `base_url|token_hash`; TTL (minutes); `get` / `set` / `get_ignore_ttl` / `clear_all` / `stats_for_key`; disk persist: `save_to_disk(key)`, `load_from_disk(base_url)`, `delete_disk_cache(base_url)`. Cache entry shape: `device_types`, `power_ports` (dict of dt_id → list of templates), `endpoint`, `ts`. |
| **Helper functions** | `_cache_dir()` (QStandardPaths.AppDataLocation), `_url_to_cache_filename(base_url)` (SHA256 prefix); CSV: `_norm()`, `_manufacturer_from_dt()`, `_power_port_type_value()`, `_numeric()`, `build_audit_rows()`, `write_csv()`. |
| **IncrementalSyncWorker** (QThread) | Fetches device types, detects power-port endpoint, fetches all power port templates via `get_power_ports_by_device_type_id()`, sets cache, calls persist callback, emits progress/finished_success/finished_error. |
| **AuditWorker** (QThread) | Uses cache if present and valid; else fetches device types, detects endpoint, fetches power templates via `get_power_ports_by_device_type_id()`, updates cache and optionally saves to disk; builds rows with `build_audit_rows()`, writes CSV with `write_csv()`, emits progress/finished_success/finished_error. |
| **SettingsDialog** | UI for URL, token (password field), Verify SSL, Use system trust store, Test Connection, Clear Cache, cache stats (device types count, power ports count, last fetch, Sites N/A); load/save via QSettings and keyring. |
| **MainWindow** | Sync status widget, “Audit Device Type Power Ports” button, “Sync with NetBox” button, status label, progress bar, File→Settings, Help→About; wires workers and cache persist. |
| **Entrypoint** | `main()`: QApplication, MainWindow, `app.exec()`. |

### Data Flow
- **Sync:** MainWindow → IncrementalSyncWorker → NetBoxClient (get_device_types → detect_power_port_endpoint → get_power_ports_by_device_type_id) → CacheManager.set() → persist_callback (save_to_disk) → MainWindow (status/indicator).
- **Audit:** MainWindow (optional load_from_disk into cache) → AuditWorker → cache.get() or NetBoxClient (get_device_types → detect_power_port_endpoint → get_power_ports_by_device_type_id) → CacheManager.set/save_to_disk → build_audit_rows → write_csv → MainWindow (success/error).
- **Test Connection:** SettingsDialog → NetBoxClient.test_connection() (GET /api/) → message box.

### External Dependencies
- **Libraries (requirements.txt):** PySide6 (≥6.5.0), requests (≥2.28.0), truststore (≥0.8.0), keyring (≥24.0.0).
- **External services:** NetBox REST API (user-supplied base URL); keyring backend (OS-specific) for token storage when keyring is installed.
- **Optional:** If keyring is missing, token is session-only and user is warned on Save in Settings.

---

## 3. NetBox Integration

### Endpoints Called
- **GET /api/** — Used only for Test Connection (no schema dependency).
- **GET /api/dcim/device-types/** — Paginated list of device types. No filter; `limit` default 100 in `_paginate`.
- **GET /api/dcim/power-port-templates/** — Power port templates. Used in two ways:
  - **Endpoint detection:** With query param `device_type_id=<id>` or `device_type=<id>` (tried in order); first candidate returning HTTP 200 is stored in `_power_port_endpoint`.
  - **Bulk fetch:** Same path with no filter; paginated to retrieve all templates. For “nested” variant, list path is still `/api/dcim/power-port-templates/` for bulk.
- **GET /api/dcim/device-types/{id}/power-port-templates/** — Alternative (nested) form tried during detection; if this is the one that returns 200, bulk fetch still uses the list path above.

Detection order in `POWER_PORT_CANDIDATES`: (1) `device_type_id`, (2) `device_type`, (3) nested `device-types/{id}/power-port-templates/`. First success wins; no fallback after.

### Objects Exported
- **Device types:** From `/api/dcim/device-types/` results. Fields used: `id`, `manufacturer` (object or scalar), `model`, `slug`, `part_number`, `last_updated` (only referenced in code for potential future use; not in current CSV).
- **Power port templates:** From `/api/dcim/power-port-templates/` (bulk). Fields used: `id`, `name`, `label`, `type` (object or scalar), `maximum_draw`, `allocated_draw`, `description`, `device_type` (for grouping by device type id).

### Pagination
- Implemented in `NetBoxClient._paginate(path, params)`.
- Uses `limit=100` (or passed-in params); builds initial URL from `base_url + path` and `params`.
- Loop: `GET url` (first time with params, then `url` is full `next` URL from response); `data = r.json()`; `results = data.get("results", [])`; extend list; `url = data.get("next")`. Stops when `next` is falsy.
- All list endpoints use this; no cursor or offset logic beyond NetBox’s `next`.

### Authentication
- **Method:** HTTP header `Authorization: Token <token>`.
- **Storage:** keyring (service name `KEYRING_SERVICE = "NetBox Power Port Audit"`, key = URL or `KEYRING_KEY`). Token never logged or shown in UI/errors.
- **Cache key:** Token is not stored in cache; cache key uses `hashlib.sha256(token).hexdigest()[:16]` via `CacheManager._token_hash`.

### Assumptions About NetBox Schema
- Device types list returns objects with at least `id`; first element is used for `detect_power_port_endpoint(sample_device_type_id)`.
- Power port template list returns objects with `device_type` (id or object with `id`) for grouping in `get_power_ports_by_device_type_id`.
- API responses are JSON with `results` and `next` for list endpoints.
- Optional: `manufacturer` as object with `name` or `slug`; `type` as object with `value`, `label`, or `name` — normalized by `_norm()` / `_power_port_type_value()`.

---

## 4. Data Processing Logic

### How Device Types Are Analyzed
- **No filtering:** All device types from the paginated list are included.
- **Order:** Preserved from API (order of `device_types` and then, per device type, order of `power_ports_by_dt_id[dt_id]`).
- **Grouping:** Power port templates are grouped by device type id in `get_power_ports_by_device_type_id()`: for each template, `dt_id = template["device_type"]["id"]` or `template["device_type"]`; `power_ports_by_dt_id.setdefault(dt_id, []).append(t)`. Device types with no templates get `power_ports_by_dt_id.setdefault(dt_id, [])`.

### How Power Fields Are Detected
- **Endpoint detection:** No schema introspection. Three URL/param variants are tried with a real `device_type_id`; the first HTTP 200 sets `_power_port_endpoint`. No parsing of response body for “power” semantics.
- **Field extraction:** Power port fields are read only if present in the API response: `name`, `label`, `type`, `maximum_draw`, `allocated_draw`, `description`. Missing or null → blank in CSV (see `_norm`, `_power_port_type_value`, `_numeric`).

### Heuristics / Regex
- **None.** No regex. Normalization is:
  - `_norm(val)`: None/NaN → ""; dict → `value` or `label` or `name`; else `str(val).strip()`.
  - `_power_port_type_value(pp)`: `pp["type"]` passed through `_norm`.
  - `_numeric(val)`: float(val) or None.
- Manufacturer from device type: `_manufacturer_from_dt(dt)` uses `manufacturer["name"]` or `["slug"]` if dict, else `_norm(manufacturer)`.

### Instance Counts
- **Power port count per device type:** `count_pp = len(power_ports_by_dt_id.get(dt_id, []))`.
- **Power Port column:** For multiple ports, rows get `"1 of N"`, `"2 of N"`, etc.; for a single port `"1 of 1"`; for zero ports blank. No separate “instance count” column; multiplicity is expressed by multiple rows per device type and the “Power Port” column.

---

## 5. Output Artifacts

### Files Generated
- **User-chosen CSV:** Path from Save File dialog when user clicks “Audit Device Type Power Ports”. Single file per run.
- **Persistent cache file:** `{AppData}/NetBoxPowerPortAudit/cache/cache_{24-char-hex}.json`. Written by `CacheManager.save_to_disk(key)`; read by `load_from_disk(base_url)`; deleted by `delete_disk_cache(base_url)` on Clear Cache.

### Structure and Purpose
- **CSV:** Audit report: one row per device type per power port (or one row per device type with empty power columns). UTF-8, comma-separated, standard CSV quoting via `csv.DictWriter`.
- **Cache JSON:** Reusable snapshot for offline audit and faster re-runs. Contains `device_types` (list), `power_ports` (object with string keys of device type id → list of template objects), `ts` (float), `endpoint` (string). Not intended for direct consumption by other tools.

### CSV Column Definitions
Defined by `CSV_HEADERS` and populated in `build_audit_rows()`:

| Column | Source | Notes |
|--------|--------|--------|
| Manufacturer | Device type `manufacturer` (name or slug) | Via `_manufacturer_from_dt(dt)` |
| Model Name | Device type `model` | Via `_norm(dt.get("model"))` |
| Power Port | Computed | `"1 of N"` … `"N of N"` or `"1 of 1"`; blank if no ports |
| Name of power port | Template `name` | `_norm(pp.get("name"))` |
| Type | Template `type` | `_power_port_type_value(pp)` (value/label/name if object) |
| Maximum draw | Template `maximum_draw` | Integer string or blank |
| Allocated Draw | Template `allocated_draw` | Integer string or blank |
| Description | Template `description` | `_norm(pp.get("description"))` |

### JSONL
- **Not used.** The application does not produce or consume JSONL. Cache is a single JSON object in one file.

---

## 6. Error Handling & Logging

### API Failures
- **test_connection():** Catches `SSLError`, `Timeout`, `RequestException`, generic `Exception`; returns `(False, message)` with message truncated to 200 chars; never includes token. Logs exception with `logger.exception` only for generic Exception.
- **detect_power_port_endpoint():** Per candidate: try GET; on any exception or non-200, continue to next candidate. If all fail, returns `(False, "Power port endpoint not found; check NetBox version/API.")`.
- **_paginate():** `r.raise_for_status()` — HTTP errors propagate. No explicit handling of 4xx/5xx in pagination loop.
- **AuditWorker.run() / IncrementalSyncWorker.run():** Top-level `except requests.exceptions.RequestException` and `except Exception`; both call `logger.exception` and emit `finished_error.emit(msg)` with truncated message. UI shows critical message box.

### Retry Logic
- **None.** No retries for failed requests or transient errors.

### Logging Strategy
- **Logger:** `logging.getLogger("NetBoxPowerPortAudit")`; configured in module with `logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"`.
- **Convention:** No token or sensitive data in log messages. Logs: endpoint variant on success (`logger.info`), failed endpoint tries (`logger.debug`), keyring/cache/disk warnings (`logger.warning`), and exception tracebacks (`logger.exception`) for connection/sync/audit failures.

---

## 7. Configuration & Environment Variables

### Required (for full operation)
- **NetBox URL:** Must be set in Settings (stored in QSettings under `SETTINGS_ORG`/`SETTINGS_APP`, key `SETTINGS_URL`). No environment variable; UI only.
- **API token:** Must be provided in Settings (or previously saved in keyring for that URL). No env var.

### Optional
- **Verify SSL:** QSettings key `SETTINGS_VERIFY_SSL`; default True.
- **Use system trust store:** QSettings key `SETTINGS_USE_TRUSTSTORE`; default True; requires `truststore` package and calls `truststore.inject_into_ssl()` once.
- **Cache enabled:** QSettings key `SETTINGS_CACHE_ENABLED`; default True.
- **Cache TTL (minutes):** QSettings key `SETTINGS_CACHE_TTL`; default 15; range in UI 1–1440.
- **Last sync time:** QSettings key `SETTINGS_LAST_SYNC_TIME` (float timestamp); used for “Last sync” display only.

### Defaults and Assumptions
- No config file; all persistent settings via QSettings (platform-specific location) and keyring.
- Timeout for HTTP: `(15, 60)` (connect, read) in `NetBoxClient.__init__`.
- Pagination default `limit=100` in `_paginate`.
- Cache directory: `QStandardPaths.writableLocation(AppDataLocation)/NetBoxPowerPortAudit/cache`.

---

## 8. Current Limitations

- **Read-only:** No NetBox write-back; no PATCH/POST/DELETE.
- **No retries:** Single attempt per request; transient failures require user to re-run Sync or Audit.
- **Single NetBox instance per cache key:** Cache key is `base_url|token_hash`; multiple URLs each have separate cache; no in-app selector for “which NetBox” after the fact (UI uses one URL from settings).
- **Power-port endpoint:** If NetBox version does not support any of the three tried variants, the app fails with a fixed error message; no fallback or custom endpoint config.
- **Bulk power-port list:** If a NetBox deployment only supports the nested endpoint and rejects unfiltered GET `/api/dcim/power-port-templates/`, bulk fetch could 400/404; code assumes list endpoint accepts no filter after detection.
- **No rate limiting:** Beyond the removed per–device-type delay in sync, there is no client-side rate limiting; large instances could hit NetBox rate limits.
- **Token in memory:** Token is held in `NetBoxClient` and in UI controls; process memory could be inspected. Keyring avoids disk persistence but not runtime exposure.
- **CSV only:** No other export formats (e.g. JSON, JSONL, Excel).
- **Device types only:** No sites, devices, or other object types; “Sites cached” is hard-coded N/A.
- **Sync is full refresh:** IncrementalSyncWorker always fetches all device types and all power port templates; it does not use `last_updated` or conditional GET to reduce payload.
- **No schema version check:** NetBox API version or schema version is not checked; future API changes could break parsing.

---

## 9. Extension Points

- **Power research automation:** After `build_audit_rows()` (or inside `AuditWorker.run()` after fetching), a plugin could run: take `device_types` and `power_ports_by_dt_id`, add columns or rows (e.g. recommended capacity, compliance flags), or call external APIs for power specs before `write_csv()`. Alternatively, post-process the CSV file on disk.
- **Validation logic:** Before or after `build_audit_rows()`: validate `maximum_draw` vs `allocated_draw`, or manufacturer/model against an allow-list; add a “Validation” column or filter rows; emit warnings in UI or to log. Could be a separate function called from `AuditWorker.run()`.
- **NetBox write-back:** Would require a new code path (e.g. “Update NetBox” button or export option): read CSV or in-memory rows, map columns back to NetBox PATCH payloads for device types or power port templates, call `requests.patch()` (or put) with same session/token. Token must have write scope. Best implemented in a dedicated class (e.g. `NetBoxWriter`) and guarded by confirmation and optional dry-run.
- **Additional endpoints:** `NetBoxClient` can be extended with more methods (e.g. sites, devices); cache and UI could be extended to show or export those. Cache payload already has a flexible shape (device_types, power_ports, ts, endpoint).
- **Export formats:** `write_csv()` could be complemented by `write_json()` or `write_jsonl()` using the same `rows` from `build_audit_rows()`; format choice in Save dialog or Settings.

---

## 10. Security Considerations

- **API token:** Sent only in `Authorization: Token <token>` header. Never logged; never included in error messages (truncated messages use `str(e)[:200]`). Stored with keyring when available; if not, in-memory only with user warning.
- **Cache:** Cache key uses SHA256 of token (first 16 hex chars); token itself is not written to disk. Cache JSON contains device types and power port data (no token). Cache file name is derived from URL hash only (`_url_to_cache_filename`).
- **SSL:** User can disable “Verify SSL certificates” (verify=False); app warns on `http://` URL. “Use system trust store” uses `truststore.inject_into_ssl()` so system CAs are used when verify is True; no custom CA bundle path.
- **Risks:** Token in process memory; no token rotation or expiry handling; no audit trail of who ran audits; cache file is user-readable (same as app data). Improvements: optional token encryption at rest for keyring, redaction of URL in logs if sensitive, and optional audit log of export actions.

---

*Document generated from codebase analysis. File: `netbox_power_port_audit_app.py`; launchers: `run_app.ps1`, `run_app.bat`; config: `requirements.txt`.*
