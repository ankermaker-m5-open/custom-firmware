# Client-app API (`/api/v1/*`)

Public interface for the Linux desktop app, the iOS app, and anything
else we build on top. Stable contract — printer-facing endpoints are
free to change; this surface is semver-governed.

## Auth

Phase-0 (now): shared bearer token. Every request must include:

```
Authorization: Bearer <APP_API_TOKEN>
```

WS: pass `?token=<APP_API_TOKEN>` in the query.

Phase-1 (planned): per-user accounts, OAuth2 code+PKCE so both iOS
and desktop can log in without a browser dance. Same dependency,
different implementation — route handlers won't change.

## Printers

### `GET /api/v1/printers`

Returns all printers the backend has heard from via MQTT recently.

```json
[
  {
    "sn":               "${M5_PRINTER_SN}",
    "online":           true,
    "firmware_version": "V3.3.20_3.2.2",
    "nozzle_temp_c":    21.53,
    "bed_temp_c":       22.05,
    "job_state":        "idle",
    "job_progress":     null
  }
]
```

### `GET /api/v1/printers/{sn}`

Same shape, one record.

## Firmware

### `GET /api/v1/firmware`

List available OTA bundles.

```json
[
  {
    "name":     "ANKER_5X_V3.3.20_3.2.2mod1.zip",
    "size":     66445376,
    "md5":      "<md5>",
    "version":  "V3.3.20_3.2.2mod1"
  }
]
```

### `POST /api/v1/firmware/upload` (multipart)

Fields:
- `bundle` (file) — the pre-encrypted .zip
- `session_key_hex` (string) — 64 hex chars
- `version` (string) — rom_version advertised to the printer

Pre-encryption typically happens at build time using
`scripts/build_ota_bundle.py`.

## WebSocket — `/api/v1/ws`

```
ws(s)://<backend>/api/v1/ws?token=<APP_API_TOKEN>
```

### Events from server → client

Every decoded MQTT `/phone/maker/<SN>/notice` publish is forwarded:

```json
{
  "type":      "notice",
  "sn":        "${M5_PRINTER_SN}",
  "timestamp": 1796760926,
  "uuid":      "<example-session-uuid>",
  "nonce":     6423,
  "body": [
    {"commandType": 1003, "currentTemp": 2153, "targetTemp": 0},
    ...
  ]
}
```

### Commands client → server

```json
{
  "type":    "command",
  "sn":      "${M5_PRINTER_SN}",
  "payload": [{"commandType": 1001, "value": 1}]
}
```

Server responds `{"ok": true}` on success or `{"error": "..."}`. The
payload is AES-encoded on the backend and published on
`/device/maker/<SN>/command`.

## Error shape

Standard FastAPI — HTTP status + `{"detail": "<string>"}`. 401 on no
token, 403 on bad token.

## Versioning

- Additive changes: new fields, new events, new endpoints — safe.
- Breaking changes: new major prefix (`/api/v2/...`).
- Phase-0 token auth → Phase-1 OAuth2 is a pure additive change:
  `Authorization: Bearer <token>` still accepted for a deprecation
  window; new flow adds OAuth endpoints under `/auth/`.
