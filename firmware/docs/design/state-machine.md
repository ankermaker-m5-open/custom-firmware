# Agent state machine

Fine-grained with 9 states. Drives every other Phase-1 design decision
(what the WS protocol reports, what the LCD shows, which commands the
agent accepts, what the error UI says).

## States

```
         ┌─────────┐
         │ offline │                    initial state
         └────┬────┘
              │ Marlin handshake complete
              │ (M3003 read reply)
              ▼
    ┌───────────────────────────────────────────────────┐
    │                                                   │
    │                   ┌──────────┐                    │
    │                   │ cooling  │   T₀ ≥ 50 °C after │
    │                   └────┬─────┘   job complete     │
    │                        │                          │
    │              T₀ < 50 °C│                          │
    │                        ▼                          │
    │   ┌──────────────► idle ◄────────────────────┐    │
    │   │                  │                       │    │
    │   │                  │ G28                   │    │
    │   │                  ▼                       │    │
    │   │              ┌────────┐                  │    │
    │   │              │ homing │                  │    │
    │   │              └────┬───┘                  │    │
    │   │                   │ G28 done             │    │
    │   │                   ▼                      │    │
    │   │              ┌──────────┐                │    │
    │   │              │ leveling │                │    │
    │   │              └────┬─────┘                │    │
    │   │                   │ G29 done             │    │
    │   │                   ▼                      │    │
    │   │              ┌─────────┐    temp set     │    │
    │   │              │ heating │◄────────────────┘    │
    │   │              └────┬────┘                      │
    │   │                   │ target reached            │
    │   │                   ▼                           │
    │   │              ┌──────────┐                     │
    │   │              │ printing │                     │
    │   │              └────┬─────┘                     │
    │   │                   │ pause                     │
    │   │                   ▼                           │
    │   │              ┌────────┐                       │
    │   │              │ paused │                       │
    │   │              └────┬───┘                       │
    │   │                   │ resume or abort           │
    │   │                   │                           │
    │   │ job done          ▼                           │
    │   └──────────── cooling ──────────────────────────┘
    │
    │                    ┌───────┐
    │                    │ error │ fault from any state
    └───── user dismiss  └───┬───┘ (M112, thermal runaway, probe
                             │      fail, filament runout,
                             ▲      Marlin disconnect)
                             │
                      any state's fault path
```

### State definitions

| State | Meaning | How we enter | How we leave |
|---|---|---|---|
| **`offline`** | Marlin not yet responsive | boot, Marlin reboot, UART loss | handshake complete |
| **`idle`** | Ready to accept any command | handshake, cooling → T₀<50 °C, leveling/homing done | any trigger below |
| **`heating`** | Hotend or bed heating toward a target | any `M104/M109/M140/M190` with target > 5 °C over current | targets reached, aborted, or job starts |
| **`homing`** | `G28` in progress | `G28` received | `+ringbuf` goes idle after Marlin's post-home park |
| **`leveling`** | `G29` / `G34` / `anker_align` in progress | `G29`, `G34`, or auto-level trigger | leveling sequence completes or aborts |
| **`printing`** | G-code file being streamed to Marlin | `job.start` with gcode file | job completes, user pauses, user aborts, fatal error |
| **`paused`** | Print interrupted, resumable | `job.pause` during print | resume, abort, or error |
| **`cooling`** | Post-print, waiting for T₀ < 50 °C | job complete, user abort | T₀ < 50 °C → idle, OR user starts new job → heating (bypass) |
| **`error`** | Fault; needs user dismiss | fault from any state | user dismiss AFTER safety gate passes |

## Transitions — full table

| From → To | Trigger | Notes |
|---|---|---|
| `offline → idle` | Marlin answers the handshake (bare `M3003` read) | boot-time only; never before the §Recovery decision |
| `offline → printing` | agent restarted mid-print AND §Recovery says resume | read-only queries only |
| `offline → paused` | agent restarted while paused AND §Recovery says resume | same |
| `idle → heating` | Host sends `M104 S>X` or `M140 S>X` AND no job | X = current + 5 °C hysteresis |
| `idle → homing` | Host sends `G28` | from user or pre-print sequence |
| `idle → leveling` | Host sends `G29`, `G34`, or starts anker_align | |
| `idle → printing` | `job.start` from backend AND temps already correct | rare — usually goes via heating |
| `heating → idle` | All target temps reached OR target set to 0 | without job context |
| `heating → printing` | Target reached AND job queued | normal pre-print flow |
| `homing → leveling` | `G29` queued after `G28` | typical pre-print sequence |
| `homing → idle` | `G28` complete AND no follow-on | |
| `homing → printing` | `G28` as part of job pre-flight AND temps good | |
| `leveling → idle` | `G29` complete AND no job | manual auto-level |
| `leveling → printing` | leveling as part of job start AND temps good | |
| `leveling → heating` | leveling as part of job start AND temps not good | fallback only; a cold job normally goes `idle → heating → printing` |
| `printing → paused` | `job.pause` from backend / M-code pause | agent sends `M2022`; heaters stay on. The board reads nothing more until its planned moves finish, then parks at X10 Y0: expect silence apart from the 3 s report |
| `paused → printing` | `job.resume` | agent sends `M2023` |
| `paused → cooling` | `job.abort` while paused | agent sends `M2024`: queue cleared, heaters off |
| `printing → cooling` | `job.abort` while printing | same |
| `printing → cooling` | job complete (last G-code sent + queue drained) | |
| `cooling → idle` | **T₀ < 50 °C** (hotend nozzle temperature) | hard threshold, not configurable in v1 |
| `cooling → heating` | `job.start` arrives while cooling | **bypass cooldown**; user takes responsibility for bed clear |
| `cooling → error` | fault during cool | rare; typically thermistor issue |
| `any → error` | fault detected | see Faults section |
| `error → idle` | user dismiss AND safety gate satisfied | see Error dismiss gate |

## Faults — what triggers `→ error`

| Fault | Detected from | Severity | Expected recovery |
|---|---|---|---|
| **Thermal runaway** | Marlin's `MAXTEMP triggered` / `system stopped!` + watchdog reset | FATAL | user dismiss after Marlin re-handshake |
| **M112 emergency stop** | user-invoked or safety-invoked | FATAL | board halts and stays silent (no 3 s report) until power-cycled; seen live 2026-12-11, no reboot after 60 s |
| **Two-stage thermal fault** | `Demage:1 bed` or `Demage:1 hotend` | WARNING if stage 1; FATAL if stage 2 | stage 1 may auto-resolve; stage 2 → user dismiss |
| **Probe failure** | `Probing Failed` / `Probe fail!` | ERROR | user dismiss, re-level manually |
| **Nozzle MCU disconnect** | `Err:disconnect with nozzle` | ERROR | power-reset the nozzle by re-sending the threshold just read (`M3003 V<same value>`), then re-handshake |
| **Marlin bad frame** | `Request retry` | WARNING | transient, agent retries; if persists → ERROR |
| **Filament runout** | Linux `material_detect.ko` (signal path to confirm on hardware) | ERROR | pauses the print: stays in `paused`, not `error`; prompt user to swap |
| **Clogged nozzle** | `M3034`-configured nozzle alarm | ERROR | pauses the print, same as runout |
| **Cold extrusion attempt** | `cold extrusion prevented` | WARNING | silently block + log; stays in current state |
| **Marlin disconnect (host-side)** | no line of any kind for > 10 s (an idle Marlin sends only `M155` temperature reports, no `+ringbuf`) | ERROR | retry handshake; if 3 attempts fail → stay in error |

Agent emits `event.fault` on WS with `{severity, code, message, source_state}` so the app can show it.

## Error dismiss gate

User requests `error → idle` via WS `error.dismiss` or LCD "OK"
button. Agent accepts the dismiss ONLY if ALL of:

1. **Steppers are disabled.** Agent sends `M18` first if needed, or
   waits for Marlin to auto-disable after idle timeout. Enforces "no
   current flowing to motors when user is clearing an error state"
   so there's no surprise motion from residual queue.
2. **Marlin's command queue is empty and motion has stopped** (`+ringbuf:0,…`,
   then `M400` answered; the idle flag alone allows up to 3 moves left). No
   half-executed commands waiting to run after dismissal.

If either gate fails, agent responds with `error.dismiss_rejected`
and a reason. App shows "cannot clear yet — motors still energized"
or similar.

Note: deliberately NO thermal gate. Errors often happen during
heating and requiring cool-down would deadlock users. The steppers-
off + queue-empty combination is the safety posture that matters.

## Recovery — agent restarted mid-print

Applies when the saved `state.json` says `printing` or `paused`. Merges the
rules in `boot-and-services.md` §Crash recovery, `large-print-streaming.md`
§Resumability, `errors.md` and `../flows/print-job.md`. Implemented in
`internal/domain/job/recovery.go`.

**Use read-only queries until the decision is made** (`M114`, `M105`,
`+ringbuf`). Writing `M3003 V<n>`, as Anker does at every boot, power-resets the
nozzle MCU (`../marlin/anker-custom-mcodes.md`) and would ruin a live print. Checked in this order:

| # | Condition | Decision |
|---|---|---|
| 1 | Marlin rebooted | **abort** — power-loss recovery is Phase 4 |
| 2 | No reply for more than 10 s | **abort** — Marlin disconnected |
| 3 | No reply yet, or less than 500 ms since the first query | **wait** |
| 4 | Queue still has commands | **resume** |
| 5 | Queue empty, `M114` near the expected position | **resume** |
| 6 | Queue empty, position off | **abort** — `lost_sync` |

Where to resume: at `last_confirmed_cmd + 1` if the saved line matches what
Marlin last ran; otherwise at the previous layer boundary from the layer index.
If there is no index, abort with `lost_sync`.

Abort means `offline → error` with `job.resume_failed`; the user dismisses it
and restarts the print.

**"Near" is provisional:** 0.5 mm in X/Y and 0.1 mm in Z. The source docs only
say "roughly where we expected". Tune it on hardware.

## Per-state command allow-list

What the WS layer AND the LCD UI are allowed to send into Marlin at
each state. Table below lists allowed; everything else is rejected
with `error.state_disallowed`.

| State | Allowed G/M-codes | Additional WS commands |
|---|---|---|
| **offline** | (nothing — Marlin not reachable) | `cmd.status` only |
| **idle** | **everything** the catalog supports | all |
| **heating** | all status reads, additional temp changes, `M112` emergency stop, cancel-heating | `cmd.heat_cancel`, `cmd.status` |
| **homing** | **status reads (M105/M114) + temps (M104/M140/M106/M107) + M112** only. **No new motion.** | `cmd.status`, `cmd.emergency_stop` |
| **leveling** | same as homing | same |
| **printing** | status reads, temp overrides, fan, flow (M221), speed (M220), babystep (M290), pause, abort, M112 | `cmd.pause`, `cmd.abort`, `cmd.speed_scale`, `cmd.flow_scale`, `cmd.babystep`, `cmd.emergency_stop` |
| **paused** | same as printing + resume | `cmd.resume`, `cmd.abort`, `cmd.status`, everything except new motion |
| **cooling** | status reads, fan control, start-new-job (triggers → heating) | `cmd.start_job`, `cmd.status` |
| **error** | status reads, `M112` (safety net; already halted) | `cmd.status`, `error.dismiss` |

Rejection carries machine-readable reason:
`{"error":"state_disallowed","current_state":"homing","allowed":["M105","M114","M112",...],"attempted":"G0"}`

## State determination logic

How the agent decides which state it's in, since Marlin doesn't
directly report state — we infer from telemetry.

```
on each incoming Marlin line:
  if line matches 'MAXTEMP|MINTEMP|system stopped|Error:':
      new_state = error
      emit event.fault
  elif job_active and queue_depth > 0:
      new_state = printing
  elif job_paused:
      new_state = paused
  elif in_g28_sequence (ringbuf > 0 and last send was G28):
      new_state = homing
  elif in_leveling_sequence (ringbuf > 0 and last send was G29/G34/M3030):
      new_state = leveling
  elif target_temps > current + 5 and no job:
      new_state = heating
  elif just_finished_job and T0 >= 50:
      new_state = cooling
  elif T0 < 50 and no motion and ringbuf == 0:
      new_state = idle
  else:
      new_state = (keep current)

if new_state != current_state:
    emit event.state_changed
```

Sampling rate: agent re-evaluates on every Marlin response (not on
a timer), so the state change latency is bounded by the M155 S3
cadence (3 s) in steady-state, and by the response time (<100 ms)
during motion.

## What state the WS protocol MUST surface

For the app and LCD to show accurate status, the WS layer pushes
these fields in `event.telemetry` (per-second):

```
{
  "type": "telemetry",
  "state": "heating",          // one of 9 states
  "temps": { "T0": 145.3, "T0_target": 220, "B": 55.0, "B_target": 60 },
  "pos":   { "X": 117, "Y": 117, "Z": 10 },
  "job":   { "id": "...", "progress_pct": 0.0, "layer": 0, "elapsed_s": 0 },
  "ringbuf": { "queued": 1, "flag": 0 },
  "fault": null                // populated on fault
}
```

The `state` field is what everything else (LCD, iOS app, Linux app)
renders. Everything else is for drilling down.

## Version

v1 — 2026-12-08. First Phase-1 blocker resolved.
