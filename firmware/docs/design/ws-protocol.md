# Agent ↔ backend WebSocket protocol

JSON-RPC 2.0 over TLS 1.3 WebSocket. Agent dials out to backend and
holds the connection open. Control messages only; media rides HTTPS.

Implementation library (agent-side): `github.com/sourcegraph/jsonrpc2`.
Same spec can be consumed by any JSON-RPC client (iOS, Rust, web).

## Transport

| Property | Value |
|---|---|
| Scheme | `wss://` (TLS 1.3 required, no plaintext fallback) |
| Path | `/api/v1/agent` |
| Subprotocol | `m5-agent-rpc.v1` (declared on WS upgrade) |
| Auth | HTTP `Authorization: Bearer <token>` header on the WS upgrade request. Token comes from the vault (`backend_token`). |
| Encoding | UTF-8 text frames only. Binary frames rejected. |
| Compression | `permessage-deflate` allowed but not required. |
| Max frame | 1 MiB. Larger payloads move to HTTPS. |

### Who initiates

- **Agent dials out at boot and after every disconnect.** Works
  behind NAT/router without port-forwarding.
- **Push-wake** (future, reserved): backend has an out-of-band way to
  tell the agent "come back up now." The agent exposes a small
  `POST /_agent/wake` endpoint **bound to the VPN/tailnet interface
  only** (per invariant #6 in `docs/security/tls-and-vpn.md`); the
  backend reaches it over the shared tailnet. Never over a public
  route. v1 just uses the reconnect schedule; this hook is reserved
  for a future phase.

### Reconnect

Exponential backoff with jitter.

```
attempt 1: dial after 1s     ± 20% jitter
attempt 2: dial after 2s     ± 20%
attempt 3: dial after 4s
attempt 4: dial after 8s
attempt 5: dial after 16s
attempt 6: dial after 32s
attempt 7+ : dial after 60s ± 20% (plateau)
```

Agent resets the counter on a successful connect. On dial failure,
agent emits a status LED pattern on the LCD (slow-pulse amber) so
users can tell "I can see the printer but it can't phone home."

### Keep-alive

WS `ping` from agent every 30 s. If no `pong` within 15 s, agent
closes the WS and begins reconnect. Backend-initiated pings also
accepted.

## Envelope — JSON-RPC 2.0

Three message shapes. The library (sourcegraph/jsonrpc2) handles
detection + correlation.

### Request (backend → agent)

```json
{"jsonrpc":"2.0","id":42,"method":"job.start","params":{"gcode_ref":"https://backend.local:8443/api/v1/jobs/j_abc/gcode"}}
```

### Response (agent → backend)

Success:
```json
{"jsonrpc":"2.0","id":42,"result":{"job_id":"j_abc","accepted_at":"2026-12-08T13:37:40Z"}}
```

Error:
```json
{"jsonrpc":"2.0","id":42,"error":{"code":-32000,"message":"state_disallowed","data":{"current_state":"homing","attempted":"job.start","allowed_in":["idle","cooling"]}}}
```

### Notification (either direction, no reply expected)

```json
{"jsonrpc":"2.0","method":"event.state_changed","params":{"from":"idle","to":"heating","at":"2026-12-08T13:37:41Z"}}
```

## Handshake sequence

Immediately after WS open, agent sends:

```json
{"jsonrpc":"2.0","id":1,"method":"agent.hello","params":{
  "sn":"${M5_PRINTER_SN}",
  "duid":"${M5_PRINTER_DUID}",
  "agent_version":"0.1.0",
  "slot":"a",
  "hw_version":"V8111 V0.4",
  "marlin_sw":"V8111_V3.1.25",
  "nozzle_sw":"2.0.3",
  "capabilities":["camera","tailscale","ota"]
}}
```

Backend replies with:

```json
{"jsonrpc":"2.0","id":1,"result":{
  "server_time":"2026-12-08T13:37:40Z",
  "features_enabled":["timelapse","moonraker-compat"],
  "next_check_in_s":30
}}
```

After the hello exchange, agent is free to send notifications and
backend is free to send any method.

## Method registry

Methods are namespaced with `.` separators. `event.*` names are
notifications; everything else is a request with a response.

### Namespace map

| Namespace | Owner | Shape |
|---|---|---|
| `agent.*`   | both  | lifecycle: hello, health |
| `printer.*` | agent | state + telemetry queries |
| `job.*`     | backend→agent | print job control |
| `temp.*`    | backend→agent | temperature commands |
| `motion.*`  | backend→agent | homing, leveling, jogging |
| `config.*`  | backend→agent | config writes |
| `ota.*`     | backend→agent | OTA control |
| `system.*`  | backend→agent | emergency stop, reboot |
| `error.*`   | backend→agent | dismiss |
| `event.*`   | agent→backend (notifications) | state changes, telemetry, faults, job lifecycle |

### Request methods — detailed

#### `agent.hello` — handshake
Params: see above.
Result: `{server_time, features_enabled, next_check_in_s}`.

#### `agent.health` — periodic health check (backend-initiated)
Params: none. Agent replies with `{uptime_s, cpu_pct, mem_mb, state}`.

#### `printer.get_state`
Params: none.
Result: full state snapshot (`state`, `temps`, `pos`, `job`, `ringbuf`, `fault`).

#### `printer.list_mcodes`
Params: none. Result: the list of M/G-codes the agent can route.
Apps use this for feature-detection.

#### `job.start`
Params: `{gcode_ref, print_opts?}`. `gcode_ref` is an HTTPS URL on
the backend; agent GETs it. `print_opts` may include
`{filament_profile_id, layer_height_override, start_z, pause_at_layer}`.
Result: `{job_id, accepted_at}`. Fails with `state_disallowed` if
not in `idle` or `cooling`.

#### `job.pause`
Params: `{reason?}`. Result: `{paused_at}`. Fails if not `printing`.

#### `job.resume`
Params: none. Result: `{resumed_at}`. Fails if not `paused`.

#### `job.abort`
Params: `{reason?}`. Result: `{aborted_at}`. Valid from
`printing` or `paused`.

#### `job.get`
Params: `{job_id}`. Result: job record (status, elapsed, layer, bytes_sent).

#### `job.list`
Params: `{limit?, offset?, since?}`. Result: paginated job history.

#### `job.set_speed`  /  `job.set_flow`
Params: `{scale_pct}` (10–400). Result: `{applied_at, scale_pct}`.

#### `job.babystep`
Params: `{delta_z_mm}` (±0.05 typical). Result: `{total_babystep_mm}`.

#### `temp.set`
Params: `{heater:"hotend"|"bed", target_c}`. Result: `{applied_at}`.
Rejected if `target_c > HEATER_x_MAXTEMP`.

#### `temp.off`
Params: `{heater?}` (default = all heaters). Result: `{applied_at}`.

#### `motion.home`
Params: `{axes?: ["X","Y","Z"]}` (default = all). Result: `{completed_at}`
once homing completes. Rejected during `printing`/`paused`/`homing`/
`leveling`.

#### `motion.level`
Params: `{temperature_c?}` (bed temp during leveling, default 60).
Result: `{completed_at, mesh}`.

#### `motion.jog`
Params: `{axis:"X"|"Y"|"Z"|"E", delta_mm, feedrate_mm_min?}`.
Result: `{new_position}`. Requires homed state.

#### `config.get`
Params: `{section?}` (`"prefs"|"identity"|"wifi"|"tailscale"`;
omit = all). Result: the JSON of that section. **Secrets are never
returned**; wifi `password_ref` stays as a name only.

#### `config.set_wifi`
Params: `{ssid, password, security?, autoconnect?, static_ip?}`.
Agent writes `wifi.json` + vault, then runs `wpa_cli reconfigure`.
Result: `{saved_at, applied:true|false}` (`false` = saved, will apply
at next idle).

#### `config.set_tailscale`
Params: `{enabled, auth_key?, login_server?, hostname?, tags?}`.
Result: `{saved_at}`. Hook re-runs on next agent restart.

#### `config.set_prefs`
Params: partial prefs object. Result: `{saved_at, prefs}`.

#### `ota.get_status`
Params: none. Result: `{active_slot, inactive_slot_version,
pending_bundle, last_update_at, rollback_available}`.

#### `ota.start_update`
Params: `{bundle_url, sha256, signature}`. Agent downloads, verifies,
flashes inactive slot. Emits `event.ota_event` throughout.
Result: `{update_id, started_at}`. Fails if not `idle`.

#### `ota.rollback`
Params: none. Flips active slot back to prior; reboots.
Result: `{rollback_scheduled_at}`.

#### `system.emergency_stop`
Params: `{reason?}`. Sends M112. Result: `{halted_at}`.
Agent transitions to `error`.

#### `system.reboot`
Params: `{delay_s?:5}`. Reboots the Linux SoC only. Marlin stays
powered. Result: `{rebooting_at}`.

#### `error.dismiss`
Params: `{code?}`. Attempts to clear `error` state. Fails with
`-32005 error_state_not_dismissable` if the gate (steppers off +
queue drained) isn't met.

### Notification methods — detailed

All notifications include `params.at` (ISO8601 timestamp).

#### `event.state_changed`
`{from, to, at}`. Always emitted on state transition.

#### `event.telemetry`
Emitted every 1 s while agent is attached. Payload matches state
machine doc §"What state the WS protocol MUST surface".

#### `event.fault`
`{severity:"fatal"|"error"|"warning", code, message, source_state, at}`.

#### `event.job_event`
`{job_id, phase:"started"|"progress"|"paused"|"resumed"|"complete"|"aborted"|"failed", progress_pct, elapsed_s, bytes_sent, at}`.

#### `event.config_changed`
`{section:"wifi"|"prefs"|"tailscale", by:"agent"|"backend", at}`.

#### `event.ota_event`
`{update_id, phase:"download"|"verify"|"flash"|"rebooting"|"complete"|"failed", progress_pct, at, detail?}`.

#### `event.marlin_log`
Opt-in (configurable: off by default). Mirrors decrypted Marlin log
lines when backend debug is enabled. Can be high-volume.

## Error codes

JSON-RPC standard codes retained:

| Code | Meaning |
|---|---|
| `-32700` | Parse error (bad JSON) |
| `-32600` | Invalid request (missing fields) |
| `-32601` | Method not found |
| `-32602` | Invalid params |
| `-32603` | Internal error (agent bug; log it) |

Our extensions (`-32000..-32099` reserved domain):

| Code | Name | Meaning |
|---|---|---|
| `-32000` | `state_disallowed` | Command not permitted in current state. `data.allowed_in` lists states where it IS permitted. |
| `-32001` | `marlin_unavailable` | Marlin not responsive. Transient; retry or wait for `event.state_changed`. |
| `-32002` | `auth_required` | WS wasn't authenticated. Kicked by backend if agent.hello didn't precede. |
| `-32003` | `rate_limited` | Too many requests. `data.retry_after_ms`. |
| `-32004` | `printer_busy` | Another long-running command is in flight. `data.pending_method`. |
| `-32005` | `error_state_not_dismissable` | Dismiss gate not met. `data.unmet` lists which gates failed. |
| `-32006` | `safety_rejected` | Agent-side safety check failed (e.g. target temp > MAXTEMP). `data.limit`. |
| `-32007` | `not_homed` | Motion command needs homed axes; `data.axes_missing`. |
| `-32008` | `upload_not_found` | `gcode_ref` returned 404. |
| `-32009` | `signature_invalid` | OTA signature verification failed. |
| `-32010..-32019` | reserved | domain-specific future |

## Media endpoints (HTTPS, NOT WS)

Carried on HTTPS because WS-binary-framing is ugly and because these
cache well. All require the same bearer token as the WS.

| Method | Path | Purpose |
|---|---|---|
| GET  | `/api/v1/camera/<sn>/mjpeg`        | MJPEG stream (multipart/x-mixed-replace) |
| GET  | `/api/v1/camera/<sn>/still`        | single JPEG |
| POST | `/api/v1/jobs/upload`              | multipart G-code upload → returns `{gcode_ref, size, sha256}` |
| GET  | `/api/v1/jobs/<id>/gcode`          | download stored G-code |
| GET  | `/api/v1/jobs/<id>/timelapse.mp4`  | timelapse video (after post-processing) |
| GET  | `/api/v1/jobs/<id>/snapshots/<n>`  | individual frame |
| POST | `/api/v1/ota/bundles/upload`       | OTA bundle upload |
| GET  | `/api/v1/ota/bundles/<id>`         | download bundle (agent-initiated during OTA) |

All of the above except `/camera/<sn>/mjpeg` return `application/json`
error envelopes on failure, matching the JSON-RPC error structure
(for consistency):

```json
{"error":{"code":-32008,"message":"upload_not_found","data":{...}}}
```

## Versioning

- Subprotocol string `m5-agent-rpc.v1` locks major version. A `.v2`
  bumps for breaking changes.
- Additive changes within v1 are safe (new methods, new notification
  types, new optional params, new error codes).
- Agent reports its version in `agent.hello`; backend can refuse
  unsupported agents and send back `-32603` with
  `{min_agent_version, latest_agent_version}`.

## What's deliberately NOT in v1

- **Server-pushed media over WS.** Media is always HTTPS.
- **Multi-session resumption.** Each WS session is independent; no
  session cookies, no replay across reconnects (idempotent commands
  and event re-emission handle this).
- **Message signing beyond TLS.** The bearer token + TLS is our
  integrity + confidentiality. No per-message HMAC.
- **Request streaming / chunked results.** If something takes a long
  time, we reply immediately with `{accepted_at, operation_id}` and
  emit progress events separately.

## Version

v1 — 2026-12-08.
