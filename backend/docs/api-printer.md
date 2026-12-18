# Printer-facing API

What the AnkerMake M5 firmware expects to find when it dials this
backend (as redirected by rewriting `Domain` in `nvs_app`).

## Transport

- **Protocol:** HTTPS. TLS cert's SAN or CN must match the host in
  `Domain`.
- **Trust:** the printer validates against `/usr/bin/cert_ca.crt` on
  its own filesystem (libcurl `CURLOPT_CAINFO`), which is bind-mounted
  from `/usr/data/override/cert_ca.crt` after a Phase-3 push. Any
  server cert signed by that CA is accepted.
- **Encoding:** JSON request/response unless noted.
- **Base path:** `/v3/hub/…`; a handful of older `/v2/hub/…` routes
  also exist (same semantics). We mirror both where observed.

## OTA — `/v3/hub/ota/get_rom_version`

The important one. Printer polls this periodically and at boot.

Request (GET):

| Query param | Required | Meaning |
|---|---|---|
| `sn`      | yes | Printer serial number (e.g. `${M5_PRINTER_SN}`) |
| `version` | yes | Printer's CURRENT firmware version string |

Response 200:

```json
{
  "code": 0,
  "msg": "ok",
  "data": {
    "is_force_upgrade": 0,
    "rom_version":     "V3.3.20_3.2.2",
    "download_url":    "https://<backend>/firmware/<name>.zip",
    "md5":             "<md5 of the encrypted bundle>",
    "size":            66445376,
    "file_name":       "ANKER_5X_V3.3.20_3.2.2_YYMMDDHHMM.zip",
    "secret_key":      "<base64 of RSA-wrapped session key>",
    "notice_desc":     "",
    "notice_url":      ""
  }
}
```

No update available: `data: null`.

The printer:

1. GETs `download_url` and saves the ciphertext.
2. RSA-decrypts `secret_key` with its own `upgrade.key` → 32-byte AES key.
3. AES-256-CBC-decrypts the bundle (IV = 16 zero bytes).
4. Hands the inner zip to `upgrade_cmd` → writes the inactive slot →
   flips `ota` pointer → reboots.

The backend ONLY stores the ciphertext + the session key. It
RSA-wraps the session key per-request against the target printer's
`device_keys/<SN>/upgrade.pub`.

## Firmware download — `/firmware/<name>`

GET returning the raw AES-encrypted bundle. Content-Type:
`application/octet-stream`.

## Stubs — everything else under `/v3/hub/*` + `/v3/apppush/*`

The printer calls ~25 other endpoints during normal operation
(`query_device_info`, `upload_hub_params`, `get_p2p_connectinfo`,
etc.). All currently return `{"code":0,"msg":"ok","data":{}}` which
the firmware accepts without complaint.

See `backend/printer/stubs.py` for the full list. Replace each stub
with real behavior as features land (P2P relay, binding, print-job
notifications, etc.).

## Operational notes

- `Domain=https://<host>:<port>` in `nvs_app` is the single switch
  that moves the printer between clouds. Reverting to Anker is a
  one-line edit; see `scripts/push-domain-to-printer.sh --revert` (TBD).
- All request/response bodies pass through plain HTTP — no encryption
  layer on top of TLS, unlike MQTT which also has application-level
  AES. This means unmodified tcpdump + TLS proxy gives full visibility
  when debugging.
