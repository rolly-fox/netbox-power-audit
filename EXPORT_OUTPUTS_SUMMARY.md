# NetBox Power Port Audit — Export Outputs Summary

When you run **Audit** (desktop app) or **export-netbox** / **export-jsonl** (CLI), you get the following files. Naming and intent:

---

## 1. CSV (audit summary)
- **Naming:** You choose the filename when saving (e.g. `test6.csv`).
- **Content:** One row per device type × power port combination (or one row per device type if it has no power ports). Flattened columns: Manufacturer, Model Name, Power Port, Name of power port, Type, Maximum draw, Allocated Draw, Description.
- **Intent:** Human-readable, spreadsheet-friendly audit of which device types have which power ports and draw. Use for quick review and filtering.

---

## 2. Audit JSONL
- **Naming:** Same base name as the CSV, with `.jsonl` (e.g. `test6.jsonl`).
- **Content:** Same logical rows as the CSV, one JSON object per line, plus metadata: `_export_type`, `_exported_at`, `_netbox_base_url`, `_netbox_device_type_id`, `_netbox_power_port_template_id`, `_cache_used`, `_endpoint_variant`.
- **Intent:** Machine-readable audit with NetBox IDs for joining or scripting. One line = one audit row.

---

## 3. Raw device types (wrapper JSONL)
- **Naming:** `{same base name as CSV}.device_types.raw.jsonl` (e.g. `test6.device_types.raw.jsonl`).
- **Content:** One JSON object per line. Each object has `_export_type`, `_exported_at`, `_netbox_base_url`, and a **`device_type`** key whose value is the full NetBox device-type object (nested manufacturer, tags, counts, etc.) as returned by the API.
- **Intent:** Full device-type snapshot for analysis without re-calling the API. Use when you need all NetBox fields for device types.

---

## 4. device_types.jsonl (list-API export)
- **Naming:** Fixed name `device_types.jsonl` in the same directory as the CSV.
- **Content:** One **raw** device-type object per line, exactly as returned from the paginated list endpoint `GET /api/dcim/device-types/?limit=50`. Each line has the API record **plus** these metadata fields only: `_source_endpoint` (`"dcim/device-types"`), `_raw_list_url`, `_page_limit`, `_page_offset`, `_extracted_at` (UTC ISO8601).
- **Intent:** Complete, paginated dump of all device types for peer engineering and pipelines. Preserves full API shape; metadata supports traceability and debugging. **Join key for device types:** use the `id` field in each line.

---

## 5. power_port_templates.jsonl (list-API export)
- **Naming:** Fixed name `power_port_templates.jsonl` in the same directory as the CSV.
- **Content:** One **raw** power-port-template object per line, as returned from `GET /api/dcim/power-port-templates/?limit=50`. Includes nested **`device_type`** (with `id`, `display`, etc.). Same metadata fields added: `_source_endpoint` (`"dcim/power-port-templates"`), `_raw_list_url`, `_page_limit`, `_page_offset`, `_extracted_at`.
- **Intent:** Complete, paginated dump of all power port templates for peer engineering. **Join to device types:** use `device_type.id` on each line to match `id` in `device_types.jsonl`.

---

## Quick reference

| File | Naming | Intent |
|------|--------|--------|
| CSV | You choose (e.g. `report.csv`) | Human audit: device type × power port summary |
| Audit JSONL | `{name}.jsonl` | Same as CSV + IDs, for scripts |
| Raw device types | `{name}.device_types.raw.jsonl` | Full device-type objects (wrapper format) |
| device_types.jsonl | `device_types.jsonl` | Full list-API device types + page metadata |
| power_port_templates.jsonl | `power_port_templates.jsonl` | Full list-API power port templates; join via `device_type.id` |

All JSONL files: one JSON object per line (newline-delimited). No pretty-printing; use a JSONL-aware viewer or `jq -c` for inspection.
