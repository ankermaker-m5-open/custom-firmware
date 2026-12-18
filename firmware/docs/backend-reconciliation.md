# Backend reconciliation — evolving `ankermake-m5-backend`

What survives, what gets replaced, what retires as the backend moves
from the Anker-shaped stack (printer speaks `/v3/hub/*` + MQTT) to
our custom-firmware stack (printer speaks JSON-RPC 2.0 WSS).

Ownership: `custom-firmware/backend/`
holds the evolving code. The original `ankermake-m5-backend/` is
treated as **read-only reference** (same posture as every other
`ankermake-m5-*` repo). The transition is incremental; both surfaces
coexist inside `custom-firmware/backend` behind a `LEGACY_MODE` flag
until the last Anker-shaped printer is retired or reflashed.

Decision revised 2026-12-09 mid-session: initial plan said "evolve
in place," but reference repos are off-limits — we fork once, then
evolve the fork.

## Current backend state (as of 2026-12-08)

- **~895 lines of Python** across 15 files. Small codebase.
- **FastAPI**, Pydantic models, paho-mqtt, docker-compose.
- Two primary surfaces:
  - **Printer-facing** (`/v3/hub/*` + `/v2/hub/*`) — Anker-shaped
  - **App-facing** (`/api/v1/*` + `/api/v1/ws`) — our own shape
- One out-of-band dependency: the MQTT broker (`ankermake-m5-mqtt`),
  which the printer connects to for live comms.

### Current endpoint inventory

| Group | Path | Who calls it | Purpose |
|---|---|---|---|
| OTA (printer) | `GET /v3/hub/ota/get_rom_version?sn&version` | printer | Ask for an update |
| OTA (printer) | `GET /v2/hub/ota/get_rom_version?sn&version` | printer | Same, legacy alias |
| OTA (printer) | `GET /firmware/{name}.zip` | printer | Download the bundle |
| Stubs (printer) | 30+ `/v3/hub/*` paths | printer | Return `{code:0,msg:"ok"}` to keep Anker-shaped printer happy |
| Apps | `GET /api/v1/printers` | app | List printers |
| Apps | `GET /api/v1/printers/{sn}` | app | Printer status |
| Apps | `GET /api/v1/firmware` | app | List available bundles |
| Apps | `POST /api/v1/firmware/upload` | app / CI | Upload a pre-built bundle |
| Apps | `WS /api/v1/ws?token=...` | app | Live printer events (fanned-out MQTT notices) |
| Health | `GET /healthz` | ops | liveness |

### Current MQTT shape (printer ↔ backend)

| Topic | Direction | Encoding |
|---|---|---|
| `/phone/maker/<SN>/notice` | printer → backend | AES-256-CBC(AesKey, IV=3DPrintAnkerMake) over Anker's 64B plaintext header |
| `/device/maker/<SN>/command` | backend → printer | Same encoding |

See `ankermake-m5-protocol (github.com/Ankermgmt/ankermake-m5-protocol) libflagship/mqttapi.py` for the
codec, mirrored in `backend/crypto/mqtt.py`.

## The target state (all custom-firmware printers)

Aligned with `ws-protocol.md`:

- Printer dials out to `wss://backend/api/v1/agent` (JSON-RPC 2.0).
- All printer↔backend comms on that one connection.
- Media (camera, gcode, timelapse) on HTTPS at `/api/v1/*`.
- **MQTT is gone from the printer path.** (MQTT may still exist as a
  backend-side optional republish for Home Assistant — one-way,
  backend → broker, driven by events the backend already has.)

### New endpoint inventory (target)

| Group | Path | Who calls it | Purpose |
|---|---|---|---|
| Agent | `WSS /api/v1/agent` | custom-firmware printer | JSON-RPC 2.0: commands + events |
| Apps | `WSS /api/v1/app` | iOS/Android/web app | JSON-RPC 2.0 subset: subscribe + control |
| Media | `GET /api/v1/camera/<sn>/mjpeg` | app | live stream (via backend proxy to agent) |
| Media | `GET /api/v1/camera/<sn>/still` | app | single JPEG |
| Media | `POST /api/v1/jobs/upload` | app / slicer | upload G-code |
| Media | `GET /api/v1/jobs/<id>/gcode` | agent, app | download stored G-code |
| Media | `GET /api/v1/jobs/<id>/timelapse.mp4` | app | timelapse |
| Events | `GET /api/v1/printers/<sn>/events?since=<id>` | app | catch up on missed events |
| Printers | `GET /api/v1/printers` | app | list printers |
| OTA | `POST /api/v1/ota/bundles/upload` | ops / CI | upload a signed bundle |
| OTA | `GET /api/v1/ota/bundles/<id>` | agent | download bundle (agent-initiated) |
| Devices | `POST /api/v1/devices/register` | app | register iOS/Android device for push |
| Health | `GET /healthz` | ops | liveness |

## Survival matrix

How each existing module fares.

| Module | Status | Notes |
|---|---|---|
| `backend/main.py` | 🟡 **REWRITE** | Mount order changes. `lifespan` loses the MQTT bridge, gains the WS hub + push worker. |
| `backend/config.py` | 🟡 **EXTEND** | Add APNs, FCM, SMTP, MQTT-republish settings. Add legacy-mode toggle. |
| `backend/models.py` | 🟡 **SPLIT** | `HubBaseReq/Resp`, `OtaData`, `OtaAskResp`, `AppCommand` → legacy module. `PrinterStatus` survives. New types generated from the JSON-RPC schema. |
| `backend/apps/auth.py` | 🟢 **KEEP** (expand) | Bearer-token dependency-injection pattern stays. Adds per-printer agent token + per-user token + OAuth2-PKCE (Phase 1+). |
| `backend/apps/printers.py` | 🟡 **REWRITE** | Routes stay (`/api/v1/printers[/<sn>]`), data source swaps from MQTT state cache to WS hub state cache. |
| `backend/apps/firmware.py` | 🟡 **REWRITE** | Routes keep `list` + `upload`. Bundle format changes (Ed25519-signed tar; no RSA-wrap, no AES session key). |
| `backend/apps/ws.py` | 🔴 **REPLACE** | Old ws = app ↔ backend MQTT fanout. New has two: `/api/v1/agent` (hub) + `/api/v1/app` (app-facing subset). Different auth, different envelope, different fan-out semantics. |
| `backend/printer/ota.py` | 🔴 **RETIRE** (keep in legacy mode) | Replaced by `ota.start_update` JSON-RPC call + `/api/v1/ota/bundles/<id>` download. |
| `backend/printer/stubs.py` | 🔴 **RETIRE** (keep in legacy mode) | All Anker `/v3/hub/*` paths unused once the printer runs custom firmware. Keep for stock-printer compatibility during transition. |
| `backend/mqtt_bridge.py` | 🔴 **RETIRE** (optional republish survives) | The subscribe + decode + fan-out layer dies. The publish side may reappear in `backend/push/mqtt.py` for Home-Assistant republish. |
| `backend/crypto/mqtt.py` | 🔴 **RETIRE** (keep as library) | No more Anker MQTT payloads. Move to `legacy/crypto/mqtt.py` for reference + any ongoing Anker-shaped tooling. |
| `backend/crypto/firmware_pkg.py` | 🔴 **RETIRE** (keep as library) | No more RSA-OAEP wrapping. Move to `legacy/crypto/firmware_pkg.py`. |
| `backend/firmware_mgmt/` | 🟡 **REWRITE** | On-disk store survives. File format changes to `{bundle_id}.tar + {bundle_id}.sig + {bundle_id}.meta.json`. |

### New modules to add

```
backend/
├── hub/                         # JSON-RPC 2.0 hub (agent-facing)
│   ├── server.py                # /api/v1/agent WSS endpoint
│   ├── registry.py              # per-SN connection registry
│   ├── dispatcher.py            # route commands, match responses, fan events
│   └── schema.py                # imported types from pkg/m5rpc (or local copy)
├── appws/                       # JSON-RPC 2.0 app-facing surface
│   ├── server.py                # /api/v1/app WSS endpoint
│   └── auth.py                  # per-user tokens → claims
├── events/                      # durable event buffer
│   ├── store.py                 # sqlite schema + repository
│   └── api.py                   # /api/v1/printers/<sn>/events
├── push/                        # mobile + integration delivery
│   ├── worker.py                # tails events table, dispatches
│   ├── apns.py                  # APNs (JWT + HTTP/2)
│   ├── fcm.py                   # FCM (OAuth2 + HTTP POST)
│   ├── smtp.py                  # optional email fallback
│   └── mqtt.py                  # optional republish for Home Assistant
├── media/                       # HTTPS media relay
│   ├── camera.py                # receives agent-pushed frames, fans out to viewers
│   ├── jobs.py                  # upload/download G-code, timelapse
│   └── ota.py                   # bundle upload + agent-initiated download
└── legacy/                      # Anker-compat, feature-flagged
    ├── mqtt_bridge.py           # (moved)
    ├── printer_ota.py           # (moved from printer/ota.py)
    ├── printer_stubs.py         # (moved from printer/stubs.py)
    └── crypto/
        ├── mqtt.py              # Anker MQTT codec
        └── firmware_pkg.py      # Anker OTA crypto
```

## Decision: what to do about the legacy surface

Three options considered:

| Option | Pro | Con |
|---|---|---|
| **Retire immediately** | Clean. Simpler codebase. | Any stock printer or in-transition fleet loses its backend. |
| **Keep forever** | Zero breakage risk. | Permanent dead-weight. Two auth models, two WS shapes, two OTA formats. |
| **Keep behind a feature flag through Phase 5, then remove** | Clean migration path + no stranded printers | Carries ~500 lines of code for 6-12 months |

**Chosen: option 3.** A single `LEGACY_MODE` config toggle gates the
entire legacy module tree. Default ON in v0.x releases; default OFF
in v1.0. Explicit removal in v2.0.

When `LEGACY_MODE=true`:
- Mount `backend/legacy/*` routers
- Start the MQTT bridge
- Keep `device_keys/<SN>/aes_key.hex` + `upgrade.pub` provisioning
  files

When `LEGACY_MODE=false`:
- Skip all of the above. The backend becomes "custom-firmware only."

Advantage: a single environment variable controls whether a given
deployment supports stock printers, custom-firmware printers, or
both. Operators flip it at their own pace.

## Model-by-model mapping (data)

### What app clients used to receive

```python
# old WS fanout payload (decoded MQTT notice):
{"type":"notice","sn":"AK7...","header":{...},"body":[
  {"commandType":1003,"currentTemp":21034},
  {"commandType":1081,"progress":42.3},
]}
```

### What app clients receive going forward

```json
{"jsonrpc":"2.0","method":"event.telemetry","params":{
  "sn":"AK7...",
  "temps":{"hotend_c":210.3,"target_hotend_c":210,"bed_c":60.0,"target_bed_c":60},
  "pos":{"x":117.2,"y":117.1,"z":0.4,"homed":["X","Y","Z"]},
  "job":{"id":"job_abc","progress_pct":42.3,"layer":58,"total_layers":140,"elapsed_s":4200}
}}
```

Shape is **semantically richer** (named fields vs. command-type
integers) and **per-domain-event** (telemetry vs. state vs. fault)
rather than a soup of Anker commandType tags. No reverse-engineering
required to consume.

### Translation during legacy mode

For deployments running both surfaces, the hub can optionally
synthesize Anker-shaped fanouts from JSON-RPC events to feed
unmodified legacy app code. Not planned for v1; noted here as a path
if needed.

## Auth model evolution

| Who | Current | Target |
|---|---|---|
| Printer | AES key + RSA upgrade.pub per SN (printer-side identity baked at manufacture) | Per-agent bearer token generated at provisioning; optional mTLS in Phase 5 |
| App | Single shared `APP_API_TOKEN` env var | Per-user bearer token → OAuth2 PKCE in Phase 1+ |
| Slicer | n/a | Scoped API token (Moonraker-compatible field in slicer) |

The shared `APP_API_TOKEN` is a Day-0 compromise we knew we'd fix.
Per-user tokens let us revoke one user without rotating the whole
deployment.

## WS hub internals (the biggest new module)

The hub is the heart of the new backend. It owns:

- **Per-SN connection registry.** One active WSS per printer.
  Reconnect = drop old, accept new.
- **Pending request table.** Outgoing commands (backend-initiated,
  typically from app WS) tracked by JSON-RPC `id`; replies routed
  back to the originator.
- **Event dispatch.** Every notification from the agent is written
  to the events table AND fanned out to subscribed app WS clients
  AND handed to the push worker.
- **Backpressure.** If an app client is slow, its socket queue
  bounds at 64 messages; older telemetry drops. Faults never drop.
- **State cache.** Latest `event.telemetry` per SN kept in-memory
  for fast `GET /api/v1/printers` responses.

### Pseudocode shape

```python
class AgentHub:
    def __init__(self, db, push_worker, app_bus):
        self.connections: dict[str, AgentConn] = {}  # sn -> conn
        self.pending:     dict[tuple[str,int], asyncio.Future] = {}
        self.state_cache: dict[str, PrinterState]  = {}
        self.db       = db
        self.push     = push_worker
        self.app_bus  = app_bus   # fan-out to app ws clients

    async def on_connect(self, ws):
        # handshake: wait for agent.hello
        hello = await read_jsonrpc(ws, timeout=10)
        self._validate(hello)
        conn = AgentConn(ws, hello)
        self.connections[conn.sn] = conn
        await conn.pump(self._on_message)

    async def _on_message(self, conn, msg):
        if msg.is_notification():
            self.state_cache.update(conn.sn, msg)
            await self.db.record_event(conn.sn, msg)
            await self.app_bus.fanout(conn.sn, msg)
            await self.push.offer(conn.sn, msg)
        elif msg.is_response():
            fut = self.pending.pop((conn.sn, msg.id), None)
            if fut: fut.set_result(msg)

    async def call(self, sn: str, method: str, params) -> dict:
        conn = self.connections.get(sn)
        if conn is None: raise AgentOffline(sn)
        fut = asyncio.get_event_loop().create_future()
        req_id = next_id()
        self.pending[(sn, req_id)] = fut
        await conn.send_jsonrpc_request(req_id, method, params)
        return await asyncio.wait_for(fut, timeout=30)
```

## Transition plan

### Phase 1.0 — First custom-firmware printer online

- Backend: still has the old shape, plus new `hub/` module behind a
  feature flag `ENABLE_AGENT_HUB=true`.
- `/api/v1/agent` serves the first custom-firmware agent.
- Legacy MQTT + `/v3/hub/*` still mounted. The two don't collide
  (different URL namespaces).
- Only new-code paths carry the printer; legacy code paths carry
  stock printers.
- App can see both: legacy-mode printers through the old WS, custom
  printers through either the old WS (via a translation shim, if we
  build it) or the new WS directly.

### Phase 1.5 — First iOS app shipping

- App exclusively talks to the new `/api/v1/app` WS.
- Legacy `/api/v1/ws` left mounted for the Linux desktop app (which
  came from the old protocol repo) until it's updated.

### Phase 2.0 — Default custom

- `LEGACY_MODE=false` becomes the recommended default.
- Deployments supporting stock printers opt in explicitly.

### Phase 3.0 — Legacy removal

- Legacy routes return 410 Gone.
- `backend/legacy/` directory removed.
- `ankermake-m5-mqtt` broker deployment becomes optional (only if
  the operator uses the republish feature for Home Assistant).

## What this means for the code we're about to write

- **Go client lib should be published as a Go module.** Both Python
  (backend) and Go (future tooling) can consume it. For Python, a
  small codegen step turns `api/jsonrpc.schema.json` into Pydantic
  models. Avoids double maintenance.
- **The Python `backend/hub/` module imports the schema** from the
  Go repo's `api/jsonrpc.schema.json`. One source of truth.
- **Testing: pair testing is critical.** Backend-side hub tests use
  a fake agent; agent-side WS-client tests use a fake backend. Both
  exist. They meet at a shared contract test using the schema.

## Shared contract (where the two projects meet)

```
custom-firmware/firmware/
├── api/
│   ├── jsonrpc.schema.json    # 🔵 SOURCE OF TRUTH — JSON-RPC methods + types
│   └── openapi.yaml           # 🔵 SOURCE OF TRUTH — HTTPS media endpoints
└── pkg/m5rpc/                 # Go types matching the schema

custom-firmware/backend/
├── backend/hub/schema.py      # ← generated from ../firmware/api/jsonrpc.schema.json
└── backend/media/openapi.py   # ← generated from openapi.yaml
```

Build pipeline:
1. Agent-side devs edit `api/*` in `custom-firmware/firmware`.
2. CI regenerates `pkg/m5rpc` (Go) + a Python package wheel.
3. Backend project's `requirements.txt` pins the generated Python
   wheel.
4. Schema changes ripple cleanly; no manual duplication.

## Open questions deferred to Phase 1.0 implementation

1. **MsgPack or JSON over WSS?** JSON is simpler + debuggable. MsgPack
   could cut telemetry bandwidth by ~40%. Defer; measure first.
2. **State-cache persistence.** Right now it's in-memory; a restart
   loses it. SQLite-backed is trivial; needed before we can scale to
   many printers.
3. **gRPC consideration.** Would give us free codegen in every
   language. BUT: harder to debug in a browser, no streaming-upload
   story for huge G-code files. Sticking with JSON-RPC + REST for v1.
4. **Hub HA.** Two backend instances reading one printer's events.
   Phase 5+ problem.

## Rough effort estimate

| Module | Effort | Depends on |
|---|---|---|
| `backend/hub/` | 3-5 days | `api/jsonrpc.schema.json` complete |
| `backend/appws/` | 2 days | hub |
| `backend/events/` | 1 day | — |
| `backend/push/apns.py` | 1 day | Apple dev account |
| `backend/push/fcm.py` | 1 day | — |
| `backend/media/` | 2 days | hub (for proxying to agent) |
| Legacy module reshuffle | 0.5 days | — |
| Tests (fake agent + integration) | 3 days | hub + appws |
| **Total** | **~14 days** for one engineer |

Mostly "move boxes around + wire JSON-RPC." No new algorithms.

## Version

v1 — 2026-12-09.
