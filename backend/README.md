# custom-firmware/backend

Right-to-repair cloud replacement for the AnkerMake M5. Forked from
`ankermake-m5-backend` and evolving toward the custom-firmware stack
described in `../firmware/docs/backend-reconciliation.md`.

Serves two stacks behind one process, selected by `LEGACY_MODE`:

- **Legacy** (`LEGACY_MODE=true`, 0.x default): Anker-shape `/v3/hub/*`
  + `/v2/hub/*` + `/firmware/<name>.zip` for stock printers; `/api/v1/firmware`
  bundle management; `/api/v1/ws` decoded-MQTT fanout.
- **Modern** (`LEGACY_MODE=false`): JSON-RPC 2.0 WSS endpoints for the
  custom-firmware agent (surfaces added in 19c) and native REST for
  apps (added in 19d).

The two modes coexist to support printers migrating from stock to
custom firmware without taking the backend down.

## Layout

```
backend/
├── main.py                     app factory; mounts routers per LEGACY_MODE
├── config.py                   pydantic-settings; env-driven flags
├── state.py                    shared per-SN cache (any data source writes here)
├── models.py                   core wire models (currently just PrinterStatus)
├── apps/
│   ├── auth.py                 bearer-token dependency
│   └── printers.py             GET /api/v1/printers[/<sn>]  (reads state.cache)
└── legacy/                     🔵 gated behind settings.legacy_mode
    ├── models.py               Anker-shape wire envelopes + OTA types
    ├── printer_ota.py          /v3/hub/ota/get_rom_version + /firmware/<name>.zip
    ├── printer_stubs.py        30+ /v3/hub/* no-op stubs
    ├── firmware_api.py         /api/v1/firmware — Anker-shape bundle list/upload
    ├── mqtt_bridge.py          paho-mqtt subscriber + WS fanout + state.cache writer
    ├── firmware_mgmt.py        on-disk FirmwareStore + FirmwareBundle
    ├── ws.py                   /api/v1/ws — Anker-shape fanout to clients
    └── crypto/
        ├── mqtt.py             AES-256-CBC static-IV codec (Anker payload)
        └── firmware_pkg.py     AES-CBC + RSA-OAEP session key wrap

scripts/
  build_ota_bundle.py           pack a plaintext firmware zip into legacy format
  push-domain-to-printer.sh     adb-side: point stock printer at this backend

firmware_store/    encrypted legacy OTA bundles + .meta (gitignored)
device_keys/       per-SN upgrade.pub + aes_key.hex   (gitignored)
certs/             server.crt + server.key for HTTPS   (gitignored)
tests/             pytest — covers both LEGACY_MODE values
docs/              design + ops docs
```

## Requirements

- Docker / Podman (compose) or a local Python 3.12+ venv.
- A TLS server cert for whichever hostname/IP the printer will dial.
  Can reuse the same cert the MQTT broker uses — the backend and the
  broker are logically one deployment unit.
- **Only in legacy mode:** per-printer provisioning files in
  `device_keys/<SN>/`:
  - `upgrade.pub`   — RSA-1024 public key for RSA-wrapping the OTA
    session key (lives in the printer's config partition).
  - `aes_key.hex`   — the printer's `AesKey` from `nvs_app`, 64 hex
    chars. Needed to decrypt its MQTT notice stream.

## Quick start

```bash
cp .env.example .env     # set LEGACY_MODE + APP_API_TOKEN at minimum

# Legacy mode: reuse the broker's certs
ln -s ../firmware/reference/scripts/mqtt-setup/mosquitto/certs-example/* certs/

# Launch
docker compose up -d
docker compose logs -f backend

# Health check — the response includes "legacy_mode" for quick diagnosis.
curl -ks https://localhost:8443/healthz | jq
```

Expected output:

```json
{"ok": true, "legacy_mode": true}
```

## Pointing a stock-userspace printer here, and pushing an OTA

Legacy mode only. Set `M5_BACKEND_HOST` in `~/.m5-env` first.

```bash
source ~/.m5-env
./scripts/push-domain-to-printer.sh certs/ca.crt

python3 scripts/build_ota_bundle.py path/to/firmware.zip \
    --version V3.3.20_3.2.2mod1 \
    --out firmware_store/ \
    --name ANKER_5X_V3.3.20_3.2.2mod1.zip
```

Within about 15 s the logs show an `ota_ask`. The bundle is offered at the next
one; power-cycle the printer to force it. This needs our patched `upgrade_app`
on the printer, because bundles are unsigned. Format:
`docs/firmware-pkg-format.md`.

## Running tests

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest -v
```

Tests cover both modes:
- `test_healthz_legacy` / `test_healthz_modern`
- `test_*_works_in_legacy` / `test_*_404_in_modern` — proves Anker-shape
  endpoints return 404 when `LEGACY_MODE=false`
- `test_state_cache_feeds_printers_endpoint` — proves `/api/v1/printers`
  reflects whichever data source populates the shared cache
- `test_crypto` — exercises `backend/legacy/crypto/{mqtt,firmware_pkg}`
  directly (no network/FS)

## Relationship to `ankermake-m5-backend` (reference, read-only)

This repo was initialized by copying the `ankermake-m5-backend` tree
(excluding `.git`, caches, secrets, and the firmware store). That
reference repo is treated as read-only historical material. All further
evolution happens here.

## Roadmap

See `../firmware/TO-DO.md` items 19a–19d.

- **19a** ✅ Shared contract (`api/jsonrpc.schema.json` + `api/openapi.yaml`)
- **19b** ✅ Legacy-mode toggle (this change)
- **19c** ⚪ New JSON-RPC hub (`backend/hub/`)
- **19d** ⚪ Events (sqlite) + push (APNs/FCM/SMTP/MQTT-republish)
