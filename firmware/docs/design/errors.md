# Errors, severity, and user notification

How the agent + backend + app collaborate to tell the user when
things go wrong. Severity-tiered. Durable backend buffer. Push to
mobile via APNs/FCM for urgent events. Optional MQTT republish for
Home Assistant / Node-RED integration.

## Severity ladder

Four levels. Each has a specific contract about where it surfaces
and how urgently.

| Severity | LCD | App (open) | Push (phone wake) | Log | Event buffer | Blocks print? |
|---|---|---|---|---|---|---|
| **fatal**   | 🔴 red modal + dismiss button | toast + lock-screen banner | **yes, immediate** | ndjson | yes | yes — state → `error` |
| **error**   | 🟠 amber banner at top | toast, dismissable | selected only (see §push policy) | ndjson | yes | sometimes — state may → `error` |
| **warning** | 🟡 yellow icon + text | subtle toast | no | ndjson | yes | no — print continues |
| **info**    | (none) | (none unless app is in log-tail mode) | no | ndjson | yes | no |

### Semantics

- **fatal** — safety breach or hardware unreachable. Printer is
  halted. User must physically act.
- **error** — operation failed, but the printer is still safe and
  responsive. Re-attempt may succeed. Print may or may not continue.
- **warning** — something anomalous worth logging + glancing at. No
  user action required unless it repeats.
- **info** — audit-trail or progress diagnostics. End users don't
  see these unless they turn on log-tail mode.

## Error code taxonomy

Every error carries a machine-readable `code`. Format: domain-dot-name.

```
code             : string, e.g. "thermal.maxtemp"
severity         : fatal | error | warning | info
source_state     : the state machine state we were in
message          : short English (user-facing fallback, en-US)
message_key      : i18n key for localized versions (future)
data             : code-specific additional fields
suggest_action   : {"type": "none"|"dismiss"|"retry"|"swap_filament"|…, "label": "..." }
at               : ISO8601 timestamp (agent clock)
```

### Code namespaces

| Namespace | Owner | Examples |
|---|---|---|
| `thermal.*`  | thermal subsystem    | `maxtemp`, `mintemp`, `shock`, `two_stage_1`, `two_stage_2` |
| `marlin.*`   | Marlin UART link     | `disconnect`, `bad_frame`, `frame_dropped`, `queue_full`, `probe_threshold_changed` |
| `motion.*`   | motion / homing      | `probe_fail`, `homing_fail_x`, `homing_fail_y`, `homing_fail_z`, `endstop_mismatch` |
| `nozzle.*`   | nozzle MCU link      | `disconnect`, `version_mismatch`, `comm_timeout`, `clogged` |
| `filament.*` | filament handling    | `runout`, `cold_extrusion`, `over_extrusion` |
| `job.*`      | print job            | `upload_failed`, `parse_error`, `invalid_header`, `resume_failed` |
| `agent.*`    | our own stack        | `crashed`, `watchdog_rollback`, `config_corrupt`, `low_disk` |
| `network.*`  | networking           | `backend_unreachable`, `wifi_dropped`, `tailscale_unauth` |
| `ota.*`      | OTA pipeline         | `download_failed`, `signature_invalid`, `flash_failed`, `rollback_fired` |

### Full fault catalog (mapping from state-machine doc)

| Code | Severity | Trigger (Marlin string / agent condition) | Blocks | Recovery |
|---|---|---|---|---|
| `thermal.maxtemp`    | **fatal** | `MAXTEMP triggered` | yes | user dismisses after cool-off; auto watchdog halts Marlin |
| `thermal.mintemp`    | **fatal** | `MINTEMP triggered` | yes | likely a thermistor open; hardware check needed |
| `thermal.runaway`    | **fatal** | `system stopped!` | yes | same as maxtemp |
| `thermal.shock`      | **error** | `hotend: shock error` | no | transient; auto-clears if next reading sane |
| `thermal.two_stage_1`| warning   | `Demage:1 bed` / `Demage:1 hotend` | no | log + monitor; may auto-clear |
| `thermal.two_stage_2`| **fatal** | `Demage:2 bed` / `Demage:2 hotend` | yes | dismiss after cooldown |
| `marlin.disconnect`  | **error** | no line of any kind for 10 s | sometimes | agent retries handshake 3×; if all fail → fatal |
| `marlin.bad_frame`    | warning  | `Request retry` | no | transient; agent re-sends |
| `marlin.frame_dropped`| warning  | `Repeat packet` when the frame was not a retry | no | agent re-sends it in a different form |
| `marlin.queue_full`  | warning   | `Insufficient queue space` | no | agent backs off |
| `marlin.probe_threshold_changed` | **error** | bare `M3003` differs from the cached value | yes (pre-print) | probing is unsafe until the user confirms or restores it |
| `motion.probe_fail`  | **error** | `Probing Failed`, `Probe fail!` | yes (pre-print) | re-level manually or swap probe |
| `motion.homing_fail_*` | **error** | `Error:Homing Error X_AXIS` etc. | yes | mechanical obstruction; user clears gantry |
| `motion.endstop_mismatch` | warning | Z1/Z2 align out of spec | no | log; prompt re-level if persistent |
| `nozzle.disconnect`  | **error** | `Err:disconnect with nozzle` | sometimes | power-reset nozzle by re-sending the threshold just read |
| `nozzle.comm_timeout`| warning   | M3011 S1 no response | no | retry up to 3× |
| `filament.runout`    | **error** | Linux `material_detect.ko` | yes (state → `paused`) | swap filament; resume |
| `nozzle.clogged`     | **error** | clog alarm configured by M3034 | yes (state → `paused`) | clear the nozzle; resume |
| `filament.cold_extrusion` | warning | `cold extrusion prevented` | no | preheat the hotend first |
| `job.upload_failed`  | **error** | `gcode_ref` returned non-200 | yes | user retries upload |
| `job.parse_error`    | **error** | malformed G-code line | yes | fix slicer output |
| `job.resume_failed`  | **error** | after agent crash, Marlin state unrecoverable | yes | abort + restart print |
| `agent.crashed`      | **error** | supervisor restarted agent | sometimes | auto-recovered; info'd to user |
| `agent.watchdog_rollback` | **fatal** | boot-watchdog reverted OTA | yes | user investigates why new slot failed |
| `network.backend_unreachable` | warning | WS reconnect attempt > 3 | no | keeps retrying |
| `ota.download_failed` | **error**  | download SHA mismatch or 404 | sometimes | retry OTA |
| `ota.signature_invalid` | **fatal** | bundle sig doesn't verify | yes (OTA) | OTA aborted; user reports to maintainer |
| `ota.flash_failed`   | **fatal** | mid-flash write failure | yes | rollback fires; user investigates |

## Surfaces

### LCD

The LCD state renderer has one "chrome" layer that overlays the
current screen:

- **fatal** — full-screen red modal. "⛔ Thermal runaway detected.
  Printer halted." + a dismiss button that invokes `error.dismiss`
  (gated per state-machine doc).
- **error** — amber banner across the top. "⚠ Probing failed. Print
  aborted." + a chevron → tap opens details page.
- **warning** — small yellow icon in the status bar (top-right of
  all screens). Tap opens a sheet with recent warnings.
- **info** — nothing on-screen.

LCD renders the English text by default. Phase 5+ adds i18n via
`message_key`.

### App (in-chat, while open)

- **fatal** — toast + a persistent lock-screen-style banner at the
  top of the app. "Dismiss" button mirrors the LCD dismiss.
- **error** — toast (auto-dismisses after 10 s), goes to an "Issues"
  tab for later review.
- **warning** — subtle toast, 3 s. Logged in the Issues tab.
- **info** — only visible in developer/log-tail mode.

### Push (phone wake, app closed)

Policy per your selection — events that get pushed:

- Any **fatal** event (M112 / thermal runaway / watchdog rollback / etc.)
- `filament.runout` when `pause-on-runout` is enabled
- Job completion (phase=`complete`) — even though it's not an error, uses the same channel
- `nozzle.disconnect`

Everything else: logged, visible on app open, no push.

**Push payload** (via APNs or FCM):
```json
{
  "aps": {
    "alert": {"title": "Thermal runaway", "body": "Living Room M5"},
    "sound": "default"
  },
  "m5": {
    "sn":       "AK7...",
    "code":     "thermal.runaway",
    "severity": "fatal",
    "event_id": "evt_ab12",
    "at":       "2026-12-08T13:37:40Z"
  }
}
```

The `m5` custom section lets the app deep-link into the right
printer + event detail on open.

### Agent log (`/var/lib/m5-agent/logs/`)

**Every** event lands here in ndjson, regardless of severity. One
line per event. Rotated at 10 MiB × 3 generations. Also mirrored to
the backend via WS when debug mode is enabled.

```json
{"at":"2026-12-08T13:37:40.123Z","severity":"error","code":"motion.probe_fail","state":"leveling","job_id":"job_abc","message":"Probe fail at X=117 Y=117","data":{"probe_z":-15.0,"threshold":-10.0}}
```

## Event buffer (backend side)

### Storage

Backend stores every WS event (`event.fault`, `event.state_changed`,
`event.job_event`, `event.config_changed`, `event.ota_event`) in a
sqlite table:

```sql
CREATE TABLE events (
  id          INTEGER PRIMARY KEY,
  printer_sn  TEXT NOT NULL,
  at          TEXT NOT NULL,          -- ISO8601
  kind        TEXT NOT NULL,          -- "fault" | "state_changed" | "job_event" | ...
  severity    TEXT,                   -- for fault only
  code        TEXT,                   -- for fault only
  payload     TEXT NOT NULL,          -- full JSON
  seen_by     TEXT                    -- comma-sep list of user_ids who've seen it
);
CREATE INDEX events_sn_at ON events(printer_sn, at DESC);
```

Retention: keep 30 days by default. Configurable per deployment.

### App catch-up

On app open, app calls:

```
GET /api/v1/printers/<sn>/events?since=<last_seen_id>&limit=100
```

Returns JSON list. App shows them in an "Issues" tab, marks `seen_by`
on the ones the user actually views.

### APNs / FCM delivery

**Network direction: outbound-only.** The backend dials out to Apple
and Google. Apple and Google then deliver the notification to the
user's phone directly over the carrier/Wi-Fi network. **Nothing
calls back into our backend.** This is consistent with the project's
zero-ingress invariant (see `docs/security/tls-and-vpn.md`).

```
┌─────────┐  HTTPS POST (outbound)      ┌──────────┐
│ backend │ ─────────────────────────► │ APNs /   │
│ (LAN)   │ api.push.apple.com          │ FCM      │
└─────────┘ fcm.googleapis.com          └────┬─────┘
                                             │
                                             │ Apple/Google delivers
                                             │ to the user's device
                                             │ (not back to us)
                                             ▼
                                        ┌──────────┐
                                        │ iOS app  │
                                        │ (user)   │
                                        └──────────┘
```

On a matching event:

1. Look up the user(s) registered to this printer.
2. For each registered iOS device token: POST to
   `https://api.push.apple.com/3/device/<token>` with the JWT auth +
   payload above.
3. For each registered Android device token: POST to
   `https://fcm.googleapis.com/v1/projects/<id>/messages:send`.
4. Log success/failure in `event_deliveries` table.

Required outbound endpoints (the only public-internet destinations
the backend needs):
- `api.push.apple.com` (HTTPS, port 443)
- `fcm.googleapis.com` (HTTPS, port 443)

Required inbound: **none.** The backend is never reachable from the
public internet. See the invariants list.

### Optional MQTT republish

Driven by a backend config toggle (`mqtt.republish_events: true`) +
broker config (host, port, topic prefix, credentials). When enabled,
every event is also published to:

```
m5/<sn>/events/<kind>/<code>
```

payload = the same JSON we stored in sqlite.

Home Assistant / Node-RED / anything-MQTT can subscribe. Not required
for mobile delivery; purely for home-automation integration. Reuses
the broker we already designed in `ankermake-m5-mqtt`.

## Dismissal flow (reference)

Error dismissal is already specified in `state-machine.md §Error
dismiss gate`:

- User taps "Dismiss" on LCD or `error.dismiss` from app
- Agent checks: steppers disabled + Marlin queue empty
- If gate passes: state → `idle`, event emitted
- If gate fails: `-32005 error_state_not_dismissable` with
  `data.unmet` listing the specific gate(s) still blocking

Warnings auto-clear on their own after 5 s unless they repeat within
60 s (in which case they re-arm and stay visible).

## Developer vs. end-user messages

Every error carries both:

- `message` — short English string the user sees. Example: "Probing
  failed. Try cleaning the nozzle and re-levelling."
- `data` — all the technical detail. Example:
  `{"probe_z": -15.03, "expected": [-5,5], "retry_count": 3,
    "last_marlin_line": "echo:probing Z failed."}`

End users see `message`. Developers / support see `message` + `data`
via the log tail.

## Localization (future, Phase 5+)

- Messages come with `message_key` for i18n ("thermal.maxtemp.en" →
  "Thermal runaway detected").
- English is baked in as fallback.
- Translation JSONs live on the app side, not the agent, so adding a
  language doesn't require an agent OTA.

## Testing posture

- Unit tests for every code: trigger it, assert severity + surfaces.
- Integration test (CI, future): simulated printer that fires every
  code; app + LCD show right chrome; backend stores + pushes.
- Manual safety test: live printer, force each fatal-severity error
  by sending the triggering G-code in a controlled setup. Verify
  dismiss gate behaves correctly.

## What we deliberately do NOT do

- **No remote shell on error.** Even in debug mode, users don't get
  an SSH prompt popped by the app on a fault. The log tail is
  read-only.
- **No auto-report to vendor** (us). Events stay in the user's
  backend. If the user wants to share logs, they do it explicitly.
- **No cross-printer correlation** in v1. Each printer's events are
  independent; no "all your printers had a thermal fault today"
  summary. Multi-printer dashboards land Phase 5+.
- **No SMS.** Push is enough. Email as a future add-on if people ask.

## Version

v1 — 2026-12-08.
