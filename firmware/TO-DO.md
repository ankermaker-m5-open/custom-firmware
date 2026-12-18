# custom-firmware/firmware — TO-DO

Live tracker. Current state (2026-12-11):

**Phase 0 (design) — DONE.** All 5 blockers plus the Phase-2
pre-decisions that influence Phase-1 are in. Shared contract is
written + round-trip validated. Reference directory is scrubbed +
contains everything a cold-start rebuilder needs.

**N1 (agent scaffold + state machine) — DONE 2026-12-11.**

**N2 (Marlin simulator) — DONE 2026-12-11.**

**N3 (Marlin driver) — DONE against the simulator 2026-12-11.** Not yet run
on the printer: next is a hardware smoke test (cross-compiled test binary
over adb, Anker's app paused), then N4.

Keep in sync with `docs/features/roadmap.md` (the phase plan) and
`reference/estimates-and-uncertainties.md` (budgets + deferred
items).

Status legend:
- 🟢 done
- 🟡 in progress
- ⚪ not started
- 🔵 deferred / explicitly post-MVP

---

## Phase 0 — Design (NOW)

### Marlin side (all done)

- 🟢 Full M3xxx / M2xxx / M5xxx catalog — `docs/marlin/anker-custom-mcodes.md`
- 🟢 CRC + `@...*CRC` wire framing — above doc + `anker_crc_detect.py`
- 🟢 Full G28 phase breakdown (sensorless X → Y → Z1+Z2 → probe) — above doc
- 🟢 Diff vs. upstream Marlin 2.0.x — `docs/marlin/diff-vs-upstream.md`
- 🟢 Preserved-features catalog — `docs/marlin/preserved-features.md`
- 🟢 Configuration.h / Configuration_adv.h reference with pin map —
  `docs/marlin/configuration-vs-upstream.md` (sourced against Anker's
  GPL drop at `eufymake/eufyMake-Marlin`)
- 🟢 Binary vs. reference safety sign-off —
  `docs/marlin/binary-vs-reference-safety.md`

**Residual Marlin unknowns (all non-blockers, documented):**
- `M4807 / M4808` semantics — post-DVT, no source
- `Y_CURRENT_HOME = 1546 mA` mid-cycle boost — post-DVT, no source
- Three small EEPROM-tuned deltas (E steps/mm, E feedrate,
  LIN_ADVANCE K) — all behaviorally replayable via M503 read

### OTA (all done)

- 🟢 `docs/ota/README.md` — index
- 🟢 `docs/ota/anker-reference.md` — how Anker's pipeline works
- 🟢 `docs/ota/brick-vectors.md` — per-component risk + recovery
- 🟢 `docs/ota/our-requirements.md` — safety invariants for our OTA
  - Policy locked: **mlboot NEVER flashed by m5-agent; nozzle is
    Phase 4+ only**

### Architecture overview (all done)

- 🟢 `docs/architecture.md`
- 🟢 `docs/features/{required,competitors,roadmap}.md`
- 🟢 `docs/flows/{print-job,ota-update,camera-stream,slicer-direct,
  timelapse,mobile-vpn,vpn-register}.md`
- 🟢 `docs/security/tls-and-vpn.md`
- 🟢 `docs/linux-side/anker-binaries-inventory.md`
- 🟢 `docs/go-plan/project-layout.md` (**rewritten 2026-12-08** —
  hexagonal, four cmd/ binaries including m5-lcd)
- 🟢 `docs/go-plan/coding-style.md` (**new 2026-12-08** — the
  "classes in Go" doc: struct + methods + ports-and-adapters pattern,
  10 big rules, worked example of a stateful component, linter list)
- 🟢 `docs/design/lcd-ipc.md` (**new 2026-12-08** — Unix-socket
  protocol between m5-lcd and m5-agent; JSON framing; push/intent
  catalog)

### Phase-1 blockers (writing code requires these)

| # | Item | Status | Doc target |
|---|---|---|---|
| 1 | **Agent state machine** — states, transitions, allowed commands per state | 🟢 done | `docs/design/state-machine.md` |
| 2 | **Config + secrets schema** — printer.json, wifi.json, trust.pem, tailscale.json, vault | 🟢 done | `docs/design/config-schema.md` |
| 3 | **Agent↔backend WebSocket protocol** — message envelope, every msg type, reconnect semantics | 🟢 done | `docs/design/ws-protocol.md` |
| 4 | **Boot + SysV + Go supervisor** — service dependency order, watchdog binary, failure isolation | 🟢 done | `docs/design/boot-and-services.md` |
| 5 | **Error / user-visible status paths** — severity ladder, LCD vs. app vs. log | 🟢 done | `docs/design/errors.md` |

---

## Phase 2 — Camera + LCD UI + Wi-Fi management

| # | Item | Status |
|---|---|---|
| 6a | **LCD framework choice** — LVGL locked (2026-12-08) | 🟢 done |
| 6b | **LCD screen wireframes** — ready, printing, paused, menu, error_modal, wifi_setup, ota_progress, settings | ⚪ |
| 6c | **LVGL theme + widget conventions** — colors, fonts, spacing tokens; agnostic of specific values until wireframes land | ⚪ |
| 6d | **m5-lcd process scaffolding** — cmd/m5-lcd layout, Buildroot integration, cross-compile recipe | ⚪ |
| 7 | **Wi-Fi provisioning first-time flow** — captive portal AP vs. QR scan vs. LCD entry | ⚪ |
| 8 | **Marlin driver internal control flow** — queue data structure, ringbuf-aware pacing, response parsing. (Hexagonal: lives in `internal/adapters/marlin/`.) | ⚪ |
| 8b | **Marlin simulator for CI** — `tests/fakes/marlin_sim.go` speaking `@CMD*CRC` + `+ringbuf:N,328,M`. Blocks safe test-driven development of the Marlin driver. | 🟢 done |
| 8c | **Large-print streaming** — gcode files larger than DRAM; on-disk streaming + indexed-gzip for fast resume; 4 GiB jobs partition. | 🟢 done (design) — `docs/design/large-print-streaming.md`. Code lands with 8 + 8b. |

---

## Phase 3 — Slicer-direct + timelapse polish

| # | Item | Status |
|---|---|---|
| 9 | **Moonraker API v1 subset** — which endpoints in Day-1 scope | ⚪ |
| 10 | **Filament / material profile schema** — presets vs. editable, agent-side vs. backend-side | ⚪ |
| 11 | **Timelapse slicer post-processor** — `.py` that injects park + `; TIMELAPSE_FRAME` markers | ⚪ |

---

## Phase 4+ — Nozzle OTA + advanced features

| # | Item | Status |
|---|---|---|
| 12 | **Nozzle flashing route** — two-step state (Marlin → boot → relay) | 🔵 Phase 4 |
| 13 | **Multi-printer support** — 1:N backend data model + app UI | 🔵 Phase 5+ |
| 14 | **Permissions / multi-user** — admin/operator/viewer roles | 🔵 Phase 5+ |
| 15 | **Observability spec** — metrics the agent emits | 🔵 |
| 16 | **Factory reset / recovery flow** — formal "brick to known-good" procedure | 🔵 |

---

## Mobile app (orthogonal to agent work)

Decision locked 2026-12-08: **native SwiftUI first, Jetpack Compose
later.** WS/REST surface is SDK-agnostic (JSON-RPC 2.0 + OpenAPI),
so apps consume whatever's documented without agent changes.

| # | Item | Status |
|---|---|---|
| M1 | **iOS app skeleton** — SwiftUI project, bundle id, APNs entitlement, dev account | 🔵 after Phase 1 ships |
| M2 | **iOS JSON-RPC client** — minimal Swift wrapper over URLSession WebSocket + Codable types from `pkg/m5rpc` | 🔵 |
| M3 | **iOS screens** — printer list, current state, job detail, settings | 🔵 |
| M4 | **Android app skeleton** (Jetpack Compose) | 🔵 Phase 5+ |

---

## Phase 7 — Marlin replacement

| # | Item | Status |
|---|---|---|
| 17 | **Port Marlin 2.1.3 to the M5 with the stock output, safely; the end product is the porting guide.** Work in `custom-firmware/marlin/` (README, inventory, `re/notes.md` for what the V3.1.25 binary does). Done 2026-12-12: M5 settings for 2.1.3 (every value sourced), board + pins, host link (framing, +ringbuf, priority buffer, repeat drop) and pause/stop, all matching V3.1.25 as read from the binary; conformance tests (`tests/conformance`) pass on the simulator and on a host build of the port. Also done 2026-12-12: thermistor tables; STM32 build linked at 0x08040000 behind stock boot2 (`scripts/package.sh`), stock UART pins and clock; nozzle board link for this printer's old (STM8S) board, with host tests, and the hotend heater held off until the board type is known; board revision (`hw_ver = 0` on this printer) and the stock temperature safety layer read from the V3.1.25 binary, host-tested against the printer's own logged lines, in the simulator, and in a heat-up conformance scenario. Next (`marlin/inventory.md` §5): heater/motor power switches, homing, leveling, remaining Anker M-codes, planner changes; and settle whether any update path writes boot2's flash area (mlboot is never flashed). Agent: map `TempErrorCode:` lines to error events (`docs/design/errors.md`). Flash waits for v1.00 (Q2) and the backout plan in `docs/marlin/replacement-firmware.md`. | 🟡 in progress |
| 18 | **CI simulator** — Marlin sim speaking `GCP_CMD_* / xs_uart_*` | 🔵 post-MVP |

---

## Backend reconciliation (orthogonal, needs its own doc)

| # | Item | Status | Doc target |
|---|---|---|---|
| 19 | **Evolution of `ankermake-m5-backend`** — Anker-shaped `/v3/hub/*` becomes legacy-feature-flag; new agent surface at `/api/v1/agent` (WSS JSON-RPC); new app surface at `/api/v1/app`; events table + push worker; legacy module reshuffle. Full survival matrix for all 15 existing files. | 🟢 done | `docs/backend-reconciliation.md` |
| 19a | **Shared contract** — `api/jsonrpc.schema.json` + `api/openapi.yaml` as source-of-truth; codegen plan for Go/Python/Swift in `api/README.md`; validator script in `scripts/validate-api.py`. Draft 2020-12 valid; 61 internal refs resolve; round-trip validated against 29 valid+invalid sample messages. | 🟢 done |
| 19b | **Legacy mode toggle** — `LEGACY_MODE` in `custom-firmware/backend/backend/config.py`; everything Anker-shape now under `backend/legacy/*`; shared `backend/state.py` cache so apps are legacy-agnostic; 14/14 tests pass in both modes. | 🟢 done |
| 19c | **New hub module** — `backend/hub/` with per-SN registry + pending-request table + event dispatch | ⚪ |
| 19d | **Events + push** — `backend/events/` (sqlite) + `backend/push/` (APNs/FCM/SMTP/MQTT-republish) | ⚪ |

---

## Next steps — the explicit sequence

All design-level blockers are cleared. Writing code is the gate.
Recommended order (each unblocks the next):

| # | Task | Why now | Where it lives |
|---|---|---|---|
| 🟢 **N1** | **Scaffold the Go agent** — create `internal/domain/`, `internal/ports/`, `internal/adapters/`, `internal/app/`, `cmd/m5-{agent,sv,bootwatchdog,lcd}/` per `docs/go-plan/project-layout.md`. Wire up go.mod. First file: `internal/domain/state/machine.go` with the 9-state machine from `docs/design/state-machine.md`. | Exercises hexagonal + coding style against real Go; discovers any design friction before it compounds. | `custom-firmware/firmware/` |
| 🟢 **N2** | **Marlin simulator** (TO-DO #8b) — `tests/fakes/marlin_sim.go` that speaks `@CMD*CRC` + `+ringbuf:N,328,M` + supports scripted fault injection. | Needed for TDD of the Marlin driver (TO-DO #8) without hardware. | `custom-firmware/firmware/tests/fakes/` |
| **N3** ✅ | **Marlin driver** (TO-DO #8) — `internal/adapters/marlin/`: `driver.go`, `framer.go`, `parser.go`, `mcodes.go`, `event.go`, `serial_linux.go`. Tested against the simulator (84%); hardware smoke test pending. | Next-most-foundational adapter after the state machine. | `custom-firmware/firmware/internal/adapters/marlin/` |
| **N4** | **WS client adapter + hub module** (parallel) — Agent side: `internal/adapters/ws/client.go` consuming `pkg/m5rpc` (generated from `api/jsonrpc.schema.json`). Backend side: TO-DO #19c, `backend/hub/`. First end-to-end JSON-RPC round-trip wire tests both. | Agent + backend meet here; schema has been validated; next real integration. | both agent + backend repos |
| **N5** | **LCD wireframes + m5-lcd scaffolding** (TO-DO #6b, #6c, #6d) — screen designs for ready/printing/paused/menu/error_modal/wifi_setup/ota_progress/settings, then the LVGL C code. Agent + LCD meet at the Unix socket protocol in `docs/design/lcd-ipc.md`. | Can be parallel with N3/N4 since it's a separate process. | `custom-firmware/firmware/cmd/m5-lcd/` |
| **N6** | **Jobs module + large-print streaming** (TO-DO #8c implementation) — `internal/adapters/storage/jobs.go` + gzip streamer. Backend-side `backend/jobs/` with layer index builder. | Depends on N3 (Marlin driver) for the streaming backpressure. | both repos |
| **N7** | **Events + push** (TO-DO #19d) — sqlite buffer + APNs/FCM/SMTP/MQTT-republish worker. | After the hub (N4) is dispatching events. | backend repo |

**Everything else** (Phase 3 Moonraker, filament profiles, timelapse
post-processor; Phase 4+ nozzle flashing, multi-printer, multi-user;
mobile app Phase 2+) is explicitly post-MVP — see
`reference/estimates-and-uncertainties.md` §Features currently deferred.

### Open from N1

- **Rootfs budget (eased: programs now live on the data partition):** a stub Go binary is already 2.1 MiB (`-s -w`, mipsle),
  against ~100 KB budgeted for `m5-sv` and ~500 KB for `m5-bootwatchdog`.
  Consider one multi-call binary. Measure inside squashfs before deciding.
- **Recovery position tolerance** (0.5 mm XY, 0.1 mm Z): accepted 2026-12-11,
  tune on hardware.
- Not built: the per-state G-code allow-list and `pkg/m5rpc` codegen.

### Decisions from the 2026-12-11 doc review

| # | Question | Answer |
|---|---|---|
| Q1 | What does an OTA update? | Only what changed; usually just our programs (`docs/flows/ota-update.md`) |
| Q2 | Flash Marlin? | Not before v1.00. Everything until then is 0.x |
| Q3 | Print-file storage | **B:** a folder on the data partition; sent compressed, stored plain, checksummed |
| Q4 | Secret vault | **V1:** one encrypted file inside `m5-agent`, sealed to the chip + eMMC IDs. No keyring daemon |
| Q5 | Power-loss recovery | Right after slicer + timelapse |

### Live checks for the next printer session (query-only)

- Bare `M420` (reports only): does a frame holding only `M420` get any `ok`?
  The V3.1.25 binary says it is both a priority and a blocking command, so
  it should get none (custom-firmware/marlin/re/notes.md).
- `M205` and `M900` (reports only): junction deviation and the `R` value.

### What N3 (the Marlin driver) must handle, learned from N2

- Two identical commands of 16+ characters in a row: the board acknowledges but
  **skips** the second. Put them in one frame or vary them.
- `G28`, `G29`, `M109`, `M190`, `M400` answer `ok` only when finished, up to
  minutes later. Use any incoming line as the sign of life, not `ok`.
- Pack several commands per frame, and trust the reported queue capacity.
- Pause, resume and abort are `M2022`, `M2023`, `M2024`.
- Never write `M3003 V`; the simulator counts such writes (`ThresholdWrites`).
- Count `ok`s for nothing: `M105` adds its own `ok T:...`. Use `+ringbuf`.
- `M114` answers twice (on arrival and when dequeued). Tag which is which.
- Ignore the 3 s ` T:` / `echo: DEBUG:` report when matching replies;
  `M155 S0` does not stop it. It is a free heartbeat.
- A half-sent frame's timeout is only reported once the next byte arrives,
  so finish every frame with `\n` and never leave one open.
- **Don't send `G4`**: dwells end on time (live 2026-12-12), but a stop sent
  during one waits for it to end. Translate it in the print stream: `M400`,
  then sleep on the host.
- `Stop` sends `M2025,M2024`: `M2024` alone waits for a running dwell,
  homing or heat-up to finish (stock reads nothing meanwhile). Expect two
  `a-STOPDDD!` lines from stock, one from the replacement firmware.
- Keep `M420` out of `Urgent` (it is refused today). On the board it is a
  priority command that waits for any running long command, and every
  priority command sent after it, `M2024` included, waits with it
  (`marlin/re/notes.md` "State commands"). It closes with its own
  `+ringbuf` then `ok`, after an `is_state_cmd:M420 ...` line.
- After `M2022` the board is deaf until planned moves finish; don't treat the
  silence as link loss while the 3 s report keeps coming. A stop sent then
  is read only afterwards.
- `M112` needs a power cycle to recover. The agent can't do that itself, so
  prefer `M2024` for aborts and keep `M112` for real emergencies.
- Open: is there a way to reset the motion board from Linux (a GPIO on the
  STM32 reset line)? Search the stock app before needing it.

### API contract gaps (needed for N4, additive)

- No endpoint for the agent to send camera or timelapse frames to the backend.
- App WebSocket requests carry no printer `sn`, so the hub can't route them.

### Check on hardware

Everything that needs someone at the printer is collected in
`../AT-THE-PRINTER.md`; add new items there.

Done 2026-12-11: query-only wire check, then motion checks (homing, repeated
move, pause/resume, stop, queue fill, dwells), all unheated. The simulator
matches; see `docs/marlin/anker-custom-mcodes.md` §What a driver must know.
Lesson: plug the printer directly into the host, because a USB hub garbled one run.

- `cmd_efuse read CHIP_ID` returns a unique, non-empty value (vault key).
- Bare `M3003` is enough after a cold boot, i.e. the nozzle works without
  Anker's `M3003 V<n>` write.
- How `material_detect.ko` reports filament runout.
- How much warning `poweroff_detect` (GPIO `PA01`) gives before power is gone.
- `/dev/net/tun` exists (needed for Tailscale).

### Known unknowns that may bite during implementation

Full list + reasoning in `reference/estimates-and-uncertainties.md`
§Known unknowns. Short form:

- **Vault key source** — `CHIP_ID` must be non-empty and unique.
- **udev timing** for LCD framebuffer at boot — may need supervisor-side wait.
- **Stream recovery mid-arc** — G2/G3 multi-parameter commands may need special handling.
- **Large bundle OTA signature verify** — Ed25519 needs whole-bundle on disk; 4 GiB jobs partition is the staging area but not benchmarked.
- **Push off-mode** — users who don't want APNs/FCM at all need an opt-out we haven't designed yet.

---

## Change log

| Date | Change |
|---|---|
| 2026-12-08 | TO-DO.md initialized; Marlin side complete through safety sign-off; policy locked for mlboot (never) + nozzle (Phase 4+) |
| 2026-12-08 | **Phase 1 design complete.** All 5 blockers done: state machine, config schema, WS protocol, boot + services, errors + notifications. Agent now has a complete design — ready to write code. |
| 2026-12-08 | **Zero-ingress invariant elevated to first-class.** 6 explicit network rules in `docs/security/tls-and-vpn.md`. Rule 6: if a feature ever needs ingress, it arrives via the user's VPN/tailnet, never via a public IP route. Mirrored in architecture.md decision #0 and ws-protocol.md push-wake section. |
| 2026-12-08 | **Phase 2 pre-decisions locked that influence Phase 1.** LCD → LVGL (separate `m5-lcd` process, 4th supervised service, Unix-socket IPC to agent). Code org → hexagonal / ports-and-adapters. Mobile → native SwiftUI (deferred). `project-layout.md` rewritten; `coding-style.md` + `lcd-ipc.md` new; `boot-and-services.md` updated with m5-lcd service. |
| 2026-12-09 | **Backend reconciliation complete** (TO-DO #19). `docs/backend-reconciliation.md`: full survival matrix for all 15 existing backend files, new module layout (`hub/`, `appws/`, `events/`, `push/`, `media/`, `legacy/`), `LEGACY_MODE` feature flag strategy, transition plan across Phase 1–3, shared-contract / codegen plan, ~14-day effort estimate. Child TO-DO items (19a–19d) added. |
| 2026-12-09 | **Shared contract committed** (TO-DO #19a). `api/jsonrpc.schema.json` (815 lines, Draft 2020-12, 28 methods + 7 notifications + 12 shared types) + `api/openapi.yaml` (509 lines, OpenAPI 3.1, 15 REST paths) + `api/README.md` (codegen for Go/Python/Swift) + `scripts/validate-api.py` (CI gate). Round-trip tested with 29 valid+invalid sample messages; one schema bug caught + fixed (`TelemetrySnapshot`/`JobSnapshot` now carry optional `at` to satisfy both query-result and event-notification uses). |
| 2026-12-09 | **Backend fork + LEGACY_MODE toggle** (TO-DO #19b). New sibling `custom-firmware/backend/` initialized from a read-only copy of `ankermake-m5-backend/`; reference repo untouched. All Anker-shape code (`printer_ota`, `printer_stubs`, `mqtt_bridge`, `crypto/{mqtt,firmware_pkg}`, Anker-shape `models`, `firmware_api`, `ws`) moved under `backend/legacy/`; new `backend/state.py` cache decouples the REST surface from the active data source. `backend/main.py` uses a factory that conditionally mounts legacy routers + starts the MQTT bridge lifespan. 14/14 pytest cases pass across both `LEGACY_MODE=true` and `LEGACY_MODE=false`. Memory added: ankermake-m5-* repos are reference-only; copy-to-custom-* for any edits. |
| 2026-12-10 | **Reference directory built + scrubbed.** `reference/` now holds a full cold-start handoff kit: REBUILD walk-through, FINDINGS, protocol references, recovery/capture/mqtt-setup/backend-setup/analysis scripts (all copied from read-only reference repos), firmware-images rebuild recipes, Anker's GPL Marlin patches, keys-provenance (pure structure, no key values). **74 printer-specific identifiers + build sha256s scrubbed** across 23 files; SHA256SUMS replaced with template; FINDINGS §9 (device identifiers) removed. Reference repos verified untouched. |
| 2026-12-10 | **Large-print streaming design** committed (`docs/design/large-print-streaming.md`). On-disk gzip streaming + indexed-gzip for fast crash recovery + layer index + 4 GiB jobs partition. Keeps per-job RAM under 20 MiB regardless of file size. Supports up to ~2 GiB jobs. |
| 2026-12-10 | **Estimates + uncertainties doc** committed (`reference/estimates-and-uncertainties.md`). Captures current budgets (DRAM/eMMC/rootfs), time estimates per phase, where estimates could be wrong, deferred features, known unknowns. |
| 2026-12-11 | **N1 done; project moved** into `ankermake-m5-protocol/custom-firmware/{firmware,backend}`. State machine, mid-print recovery decision and five `cmd/` entry points in place; four are stubs that exit non-zero. Identifiers replaced with placeholders. |
| 2026-12-11 | **Full doc review.** Duplicates merged into `backend/`; contradictions with locked decisions fixed; `M3003` corrected from "SKU" to nozzle probe threshold; scripts read `M5_*` env vars; missing flasher helpers added; factory revert refuses a non-pristine slot. Five open questions listed above. |
| 2026-12-11 | **Lost findings recovered.** Hardware notes, USB boot protocol, fast reflash, broker setup, Marlin captures and experimental tools added to `reference/`. Anker's print streaming reverse-engineered. RAM budget corrected from 128 to 72 MiB usable. Q1, Q2 and Q5 decided. |
| 2026-12-11 | **N2 done.** Byte-level Marlin simulator in `tests/fakes/`, checked against real captures. `M2021`–`M2025` corrected from "sensorless homing" to query/pause/resume/stop/clear, and `crc collision` from "bad checksum" to "repeated frame". Storage option B and vault option V1 chosen; keyring daemon dropped. |
