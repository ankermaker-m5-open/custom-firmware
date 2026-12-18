# LCD ↔ Agent IPC

How `m5-lcd` (C + LVGL) and `m5-agent` (Go) talk to each other over
a local Unix domain socket. Two processes, one-way concerns:

- **Agent → LCD:** state snapshots and events ("show this screen,"
  "the hotend is now 212°C," "fire the error modal").
- **LCD → Agent:** intents ("user tapped Pause," "user entered Wi-Fi
  SSID," "user wants to dismiss the current error").

The LCD never makes business decisions. It renders what the agent
pushes and forwards what the user touched.

## Transport

| Property | Value |
|---|---|
| Type | Unix domain socket, stream (SOCK_STREAM) |
| Path | `/run/m5-agent/lcd.sock` |
| Ownership | `m5-agent:m5-agent 0660` |
| Framing | length-prefixed: 4-byte little-endian length + payload |
| Payload | JSON (UTF-8); max 64 KiB per frame |
| Direction | bidirectional on the one socket; message `kind` disambiguates |

Why Unix socket and not DBus: 
- Lower overhead (no system-wide router)
- Private — nothing else on the system needs to see LCD traffic
- Simple C + Go implementations, no dbus library in `m5-lcd`

Why JSON and not a binary codec:
- Only ~5–50 messages/sec at steady state (not hot path)
- Debuggable with `socat` + `jq`
- No codegen; both sides hand-write the structs
- Frame overhead dwarfs encoding cost

## Message envelope

Every frame:

```json
{"kind": "<message-kind>", "seq": 1234, "data": { ... }}
```

| Field | Type | Purpose |
|---|---|---|
| `kind` | string | Identifies message type (see catalog) |
| `seq`  | uint64 | Monotonic, per-sender. Lets LCD detect missed pushes after reconnect. |
| `data` | object | Payload specific to the `kind` |

No ids/correlation — intents are fire-and-forget on the LCD side.
If the LCD needs confirmation of a command (rare), the agent pushes
a `screen` or `toast` message in response.

## Connection lifecycle

1. `m5-agent` boots; `lcdipc.Server` starts listening on `/run/m5-agent/lcd.sock`.
2. `m5-lcd` boots; its C code connects. Retries on ECONNREFUSED with
   backoff (same curve as WS reconnect: 1s, 2s, 4s, 8s, ..., 60s cap).
3. On connect, agent sends a `hello` push with the full current state
   snapshot so LCD can render immediately.
4. Agent sends `push.*` messages continuously as state evolves.
5. LCD sends `intent.*` messages when the user interacts.
6. On disconnect (either side), both go back to step 1/2.

### Hello push

```json
{"kind":"hello","seq":0,"data":{
  "agent_version":"0.1.0",
  "printer_sn":"AK7...",
  "current_state":"idle",
  "current_screen":"ready",
  "telemetry":{...full snapshot...},
  "active_job":null,
  "active_fault":null
}}
```

LCD renders from this directly; no probing needed.

## Message catalog — agent → LCD (push)

### `push.state`
Fires on every state transition.
```json
{"kind":"push.state","seq":101,"data":{"from":"idle","to":"heating","at":"..."}}
```

### `push.telemetry`
Fires every 1 s while attached. Same shape as the backend telemetry notification.
```json
{"kind":"push.telemetry","seq":102,"data":{
  "temps":{"hotend_c":210.3,"bed_c":60.0,"target_hotend_c":210,"target_bed_c":60},
  "pos":{"x":117.2,"y":117.1,"z":0.4,"e":0.0,"homed":["X","Y","Z"]},
  "ringbuf_used":128,"ringbuf_total":328,
  "job":{"id":"job_abc","progress_pct":42.3,"layer":58,"total_layers":140,"elapsed_s":4200,"eta_s":5820}
}}
```

### `push.screen`
Request LCD to switch to a specific screen.
```json
{"kind":"push.screen","seq":103,"data":{"screen":"printing","params":{...}}}
```

Valid `screen` values: `boot`, `ready`, `menu`, `print_select`,
`printing`, `paused`, `heating`, `homing`, `leveling`, `cooling`,
`error`, `settings`, `settings_wifi`, `settings_about`, `wifi_setup`,
`ota_progress`.

The agent decides when to switch; LCD obeys.

### `push.fault`
Fault occurred. LCD overlays chrome per severity (see `errors.md`).
```json
{"kind":"push.fault","seq":104,"data":{
  "code":"thermal.runaway",
  "severity":"fatal",
  "message":"Thermal runaway detected. Printer halted.",
  "suggest_action":{"type":"dismiss","label":"Dismiss"}
}}
```

### `push.fault_cleared`
Fault was dismissed or auto-resolved. LCD removes the chrome.
```json
{"kind":"push.fault_cleared","seq":105,"data":{"code":"thermal.runaway"}}
```

### `push.toast`
Transient non-fault notification: "Print started", "Wi-Fi connected",
"Settings saved".
```json
{"kind":"push.toast","seq":106,"data":{"message":"Print started","duration_ms":3000,"style":"info"}}
```

### `push.job_progress`
Fires on layer-change boundaries. Lets LCD update progress bar + ETA
without needing full telemetry parsing.
```json
{"kind":"push.job_progress","seq":107,"data":{
  "job_id":"job_abc","phase":"progress","layer":59,"total_layers":140,
  "progress_pct":42.9,"elapsed_s":4260,"eta_s":5760
}}
```

### `push.wifi_scan_result`
Response to an earlier `intent.wifi_scan`. Not periodic; one-shot.
```json
{"kind":"push.wifi_scan_result","seq":108,"data":{
  "networks":[{"ssid":"Home","rssi":-52,"security":"wpa2","known":true},...]
}}
```

### `push.ota_progress`
During an OTA.
```json
{"kind":"push.ota_progress","seq":109,"data":{"phase":"download","progress_pct":35.0,"message":"Downloading..."}}
```

### `push.config_updated`
Config changed (by backend or by user via LCD). LCD may redraw
settings screen.
```json
{"kind":"push.config_updated","seq":110,"data":{"section":"wifi"}}
```

## Message catalog — LCD → Agent (intent)

Every intent carries `data` specific to the action. Agent validates,
executes (or rejects with a `push.toast` of style `error`), and emits
appropriate `push.*` updates.

### `intent.screen_entered`
LCD telling agent which screen the user is viewing. Agent uses this
to adjust telemetry push rate (e.g., 10 Hz on `printing`, 1 Hz on
`menu`).
```json
{"kind":"intent.screen_entered","seq":501,"data":{"screen":"printing"}}
```

### `intent.start_print`
User tapped a stored G-code file on the print-select screen.
```json
{"kind":"intent.start_print","seq":502,"data":{"job_id":"job_abc"}}
```

### `intent.pause`
```json
{"kind":"intent.pause","seq":503,"data":{}}
```

### `intent.resume`
```json
{"kind":"intent.resume","seq":504,"data":{}}
```

### `intent.abort`
```json
{"kind":"intent.abort","seq":505,"data":{"confirmed":true}}
```

### `intent.temp_set`
User used the +/- buttons on the temp screen.
```json
{"kind":"intent.temp_set","seq":506,"data":{"heater":"hotend","target_c":210}}
```

### `intent.home`
```json
{"kind":"intent.home","seq":507,"data":{"axes":["X","Y","Z"]}}
```

### `intent.jog`
Touch-screen jog pad.
```json
{"kind":"intent.jog","seq":508,"data":{"axis":"X","delta_mm":10,"feedrate":3000}}
```

### `intent.dismiss_fault`
User tapped the dismiss button on an error modal. Agent checks the
dismiss gate (steppers off + queue drained) and either clears the
fault or sends a `push.toast` explaining which gate is still unmet.
```json
{"kind":"intent.dismiss_fault","seq":509,"data":{"code":"thermal.runaway"}}
```

### `intent.wifi_scan`
User tapped "Scan" on the Wi-Fi setup screen.
```json
{"kind":"intent.wifi_scan","seq":510,"data":{}}
```

### `intent.wifi_join`
User picked a network + entered password via on-screen keyboard.
```json
{"kind":"intent.wifi_join","seq":511,"data":{"ssid":"Home","password":"..."}}
```

### `intent.ota_start`
User tapped "Install Update" on a pending-OTA screen.
```json
{"kind":"intent.ota_start","seq":512,"data":{"update_id":"upd_xyz"}}
```

### `intent.ota_rollback`
Rare — user manually triggers a rollback from the Settings → System
screen.
```json
{"kind":"intent.ota_rollback","seq":513,"data":{"confirmed":true}}
```

### `intent.reboot`
Settings → System → Reboot.
```json
{"kind":"intent.reboot","seq":514,"data":{"confirmed":true}}
```

## What the LCD does NOT do

- **No direct Marlin access.** Jog intents route through the agent's
  state machine, which checks state (jog disallowed during
  `printing`, `homing`, `leveling`, `error`) and only then sends
  G-code.
- **No direct network access.** Wi-Fi join goes through the agent,
  which writes `wifi.json` + invokes `wpa_cli reconfigure`.
- **No direct filesystem writes** outside its own LVGL cache.
  Everything persistent is "intent → agent → storage."
- **No crypto, no auth decisions.** The IPC socket is already
  authenticated by Unix permissions; LCD trusts whatever the agent
  tells it and vice versa.

## What the agent does NOT do

- **No rendering.** Agent never pushes pixels, fonts, or layout
  decisions. It pushes *data*; LCD decides how to show it.
- **No animation state.** Progress bar transitions, spinner frames,
  easing curves — all LCD-side.

## Rate limiting

- `push.telemetry`: capped at 10 Hz on `printing`/`heating`/`homing`/
  `leveling`, 1 Hz otherwise. Agent decides.
- `push.state`: unthrottled (rare).
- `push.fault`: unthrottled (rare).
- `intent.*`: no agent-side rate limit; LCD-side debouncing should
  prevent hammering on button-hold.

## Backpressure

- Agent's send side uses a bounded channel (capacity 32). If LCD is
  slow to drain, the oldest `push.telemetry` is dropped (agent logs
  a warning). `push.state`, `push.fault`, and `push.ota_progress`
  are **never** dropped — they block until LCD drains.
- LCD's intent send side has a capacity-8 queue. If the user mashes
  buttons faster than the agent drains, LCD drops the newest intents
  and shows a toast "Busy — please wait."

## Versioning

- First byte of the hello payload: `"protocol":"lcd-ipc.v1"`.
- Additive changes within v1 are safe (new `kind` values with
  unknown-handler = log + ignore).
- Breaking changes bump to v2.

## Security

- Socket path is `/run/m5-agent/` with mode `0770` on the directory
  and `0660` on the socket itself. Owner `m5-agent`, group
  `m5-agent`. `m5-lcd` runs as the same user.
- No other users can connect. No remote access (Unix sockets don't
  cross the network).
- Payload data from LCD is treated as untrusted: all intent fields
  are validated by the agent before any side effect. SSID + password
  strings get length-capped at 128 bytes; numeric fields are range-
  checked (e.g., `target_c` ≤ HEATER_MAXTEMP).

## Testing

- **Fake LCD** (`tests/fakes/lcd_null.go`): implements the IPC
  protocol in-memory; CI runs the agent against it to exercise all
  `push.*` paths.
- **Fake agent** for LVGL developers: a tiny Go helper that opens
  the same socket and replays a scripted sequence of `push.*` messages,
  so LCD screens can be exercised without running the real agent.

## Version

v1 — 2026-12-08.
