# Slack-friendly copy (paste into Slack)

---

*NetBox Power Port Audit — what’s in the export bundle*

When we run an audit, you get 5 files in the folder we chose:

• *CSV* (e.g. `test6.csv`) — Audit summary. One row per device type × power port; columns like Manufacturer, Model, power port name, type, max/allocated draw. For people and spreadsheets.

• *Audit JSONL* (`test6.jsonl`) — Same rows as the CSV, one JSON per line, plus `_netbox_device_type_id` and `_netbox_power_port_template_id`. For scripts and joining.

• *Raw device types* (`test6.device_types.raw.jsonl`) — One line per device type; each line has a `device_type` key with the full NetBox object. Use when you need every field for device types.

• *device_types.jsonl* — Full list-API dump: one raw device-type object per line. We only add `_source_endpoint`, `_raw_list_url`, `_page_limit`, `_page_offset`, `_extracted_at`. Join on `id`.

• *power_port_templates.jsonl* — Same idea for power port templates (includes nested `device_type`). Join to device types with `device_type.id` → `device_types.jsonl` `id`.

All JSONL = one JSON object per line. List-API files keep the exact API shape and add the `_*` metadata fields only.
