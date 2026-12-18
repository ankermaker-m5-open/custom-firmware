# App design — Linux desktop + iOS

Forward-looking notes for the two client apps we'll build on this
backend. Shapes the API contract (which lives in `api-apps.md`) and
the repo split.

## Repos we'll end up with

| Repo | What | Language |
|---|---|---|
| `ankermake-m5`           | printer-side firmware mods | Python + C + MIPS asm |
| `ankermake-m5-mqtt`      | broker + wire codec        | mostly config + a bit of Python |
| `ankermake-m5-backend`   | REST/WS + OTA endpoint     | Python (FastAPI) |
| `ankermake-m5-core`      | shared protocol/types      | Python+JSON schema source of truth |
| `ankermake-m5-linux`     | desktop app                | Rust (iced) or Python (PyQt), TBD |
| `ankermake-m5-ios`       | iOS app                    | Swift + SwiftUI |

**Shared-contract strategy**: rather than hand-duplicate JSON models
in each app, let the backend export its OpenAPI spec at
`/openapi.json` (FastAPI does this automatically) and generate client
SDKs:

- Linux: `openapi-python-client` → typed Python package, or
  `openapi-generator-cli rust` for the Rust app.
- iOS: Apple's own `swift-openapi-generator` (official plugin) pulls
  `/openapi.json` at build time and emits Swift structs + an
  `AsyncHTTPClient` wrapper. Zero hand-written network code for REST.

Both apps consume the same spec, so a backend change can only land
after both regenerators succeed in CI.

## Data flow (end-to-end)

```
printer                 mosquitto                backend             app(s)
───────                 ─────────                ───────             ──────
publish /phone/.../notice ─────► subscribe       decode MQTT         fan-out
                                 /phone/.../notice  state cache       (WS)
                                                                     poll /printers
user tap in app ─────────────────────────────────── send command ──► fan-in
                                                                       │
                                                   encode+publish      │
                                                   /device/.../command◄┘
                        ◄── subscribe ──── printer reads & acts
```

Everything the apps show is downstream of MQTT notice stream +
backend state cache. Everything the apps do is upstream of MQTT
command stream via `send_command` on the backend. The backend is the
only thing that knows the per-device keys.

## REST vs WS vs direct MQTT

- **Clients speak REST + WS to the backend only.** Not MQTT directly.
  This keeps credentials (device AES keys, MQTT broker creds) off the
  mobile device and off laptops.
- REST for infrequent + authenticated operations (list, upload, CRUD).
- WS for continuous telemetry + command injection.
- Any binary blobs (firmware uploads, gcode uploads, camera) use REST
  POST with multipart.

## iOS specifics

- Target: iOS 17+ (SwiftUI, Observation framework).
- Networking: `URLSession` for REST; native `URLSessionWebSocketTask`
  for WS. No third-party HTTP library.
- Auth storage: Keychain for the bearer token (Phase-0) and the
  OAuth2 refresh token (Phase-1).
- Push notifications: APNs → backend fan-out from MQTT events once
  we add `/auth/register_device` + an APNs sender in the backend.
- Camera feed: backend proxies the printer's MJPEG at `/api/v1/
  printers/{sn}/camera` so the app never touches the printer directly.

## Linux desktop specifics

- Target: Linux first (Flatpak), then Windows/macOS later.
- Rust + iced OR Python + PyQt6 — both have decent CI story. Rust
  gives a smaller distribution; PyQt gives faster iteration on UI.
  Decision deferred until we have a working prototype UI.
- Local slicer integration: the desktop app embeds the slicer (same
  approach as AnkerMake Slicer does today — probably Cura engine or
  PrusaSlicer-core). Backend never slices.

## Backend changes that the apps will need

Already in place:
- `/api/v1/printers`, `/api/v1/firmware`, `/api/v1/ws`.

Near-term (before app MVP):
- `/api/v1/printers/{sn}/camera` — MJPEG proxy.
- `/api/v1/jobs` — start/stop/pause a print, upload gcode.
- `/api/v1/auth/*` — OAuth2 PKCE (replaces bearer token).
- Per-device-key storage with DB (sqlite initially, Postgres when it
  becomes a multi-user service).

Longer-term:
- Multi-user: user → printers mapping, invitations.
- Audit log of commands sent.
- Rate limit + anti-replay on MQTT publish from app.
