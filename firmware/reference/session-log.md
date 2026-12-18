# Session log — append-only

One entry per working session. Covers what was accomplished, decisions
locked, and the explicit next step. Append; do not rewrite.

---

## 2026-12-08 — Phase 0 kickoff → Phase 1 design complete

**Context on entry:** A prior session had already recovered the eMMC
read path + extracted RSA keys + decrypted the OTA bundle; the Linux
userspace was now reverse-engineered end-to-end. The decision was made
to replace it entirely with a new Go agent + custom backend.

**What got done:**

- Scaffolded `~/Projects/custom-ankerm5-firmware/` as the new design
  project.
- Wrote 10 design docs covering the Marlin side (preserved as-is),
  OTA safety invariants, system flows, Linux binary inventory, and
  a Go-plan outline. Verified the Marlin pin map by capstone-
  disassembling the stock firmware and matching peripheral base
  addresses against Anker's GPL drop.
- Wrote 5 Phase-1 blocker docs: state machine, config schema,
  WS protocol, boot + services, errors + notifications.
- Added 3 more docs when the user wanted Phase-2 pre-decisions
  that influence Phase-1: project layout (hexagonal), coding style
  ("classes in Go"), LCD IPC protocol.
- Elevated the zero-ingress rule to a first-class invariant (6
  explicit rules in `tls-and-vpn.md`), including the key corollary
  that if a feature needs ingress it goes through the user's VPN,
  never a public IP route.
- Wrote `backend-reconciliation.md`: full survival matrix of the
  existing `ankermake-m5-backend` tree (which parts of its 15 files
  survive, which retire, which get rewritten).

**Decisions locked** (full list in `decisions.md`):

- LVGL for LCD, separate `m5-lcd` process, Unix-socket IPC
- Hexagonal / ports-and-adapters for the Go agent
- Native SwiftUI for iOS; Android deferred
- APNs/FCM outbound push + optional MQTT republish
- SysV + tiny Go supervisor (not systemd; rootfs budget)
- Zero-ingress invariant (no public IP route, ever)

**End state:** Phase 0 + Phase 1 design docs complete. ~2,850 lines
across 10 docs. Agent is "ready to write code" from a design
standpoint.

**Next step for the next session:** Pick either (a) scaffold the
Go project, (b) tackle 19a (shared contract) first so both sides
share types, or (c) start the LCD wireframes.

---

## 2026-12-09 — 19a + 19b (shared contract + backend fork)

**What got done:**

- **19a — Shared contract:** Wrote `api/jsonrpc.schema.json` (Draft
  2020-12, 817 lines: 28 methods + 7 notifications + 12 shared types,
  envelope rules, 15 error codes) + `api/openapi.yaml` (OpenAPI 3.1,
  509 lines: 15 REST paths covering camera/jobs/OTA/events/printers/
  devices/health) + `api/README.md` (codegen for Go/Python/Swift) +
  `scripts/validate-api.py` (CI gate).
- Round-trip tested the JSON schema against 29 synthetic messages
  (16 valid, 13 invalid). First run failed 7 cases; test-harness had
  one bug (top-level `oneOf` was constraining nested probes) and the
  schema had one real bug (`TelemetrySnapshot.additionalProperties:
  false` rejected an `at` field added via `allOf` in the event
  variant). Fixed both; second run: 29/29 pass.
- **Mid-session correction:** The user pointed out that `ankermake-m5-*`
  repos are read-only reference. Saved
  `.claude/.../memory/reference-repos-readonly.md` so the rule
  survives into future sessions. Updated `backend-reconciliation.md`
  to say "fork once, evolve the fork" instead of "evolve in place."
- **19b — Backend fork + LEGACY_MODE:** Copied `ankermake-m5-backend/`
  → `custom-ankerm5-backend/` via rsync (excluding `.git`, caches,
  secrets, firmware store). Reorganized under `backend/legacy/*`:
  moved `printer_ota`, `printer_stubs`, `mqtt_bridge`, the
  Anker-shape `crypto/{mqtt,firmware_pkg}`, and Anker-shape models
  (`HubBaseReq/Resp`, `OtaData`, `OtaAskResp`, `AppCommand`).
  Also moved the apps-side files that depend on legacy
  (`firmware_api`, `ws`) and renamed them within `legacy/`. Kept
  `backend/apps/{auth,printers}` in place.
- Added `backend/state.py` — shared per-SN cache that any data
  source (legacy MQTT bridge today, JSON-RPC hub in 19c tomorrow)
  writes into. `apps/printers.py` now reads from it directly.
- Rewrote `backend/main.py` as a `_build_app()` factory that
  conditionally imports + mounts legacy routers based on
  `settings.legacy_mode`. Deferred imports mean non-legacy mode
  never touches paho-mqtt or legacy crypto.
- Updated tests to cover both modes: 14 pytest cases covering health,
  auth, Anker-shape 200-in-legacy / 404-in-modern, crypto
  roundtrips. All 14 pass.
- Verified reference repos **untouched** throughout: `find -newer`
  on `ankermake-m5-backend/` returns nothing.

**Decisions locked** (full list in `decisions.md`):

- Backend forked (not evolved); `custom-ankerm5-backend` is the
  editable version.
- LEGACY_MODE env var is the one deployment knob for stock
  compatibility.
- `api/jsonrpc.schema.json` + `api/openapi.yaml` are the canonical
  wire-protocol source of truth.

**End state:** Phase 1 blockers complete, shared contract written +
validated, backend fork scaffolded with legacy-mode gating. Nothing
committed anywhere — user controls first commits.

**Next step for the next session:** (continued below in the
2026-12-10 entry; superseded by that more current plan).

---

## 2026-12-10 — Reference directory + closeout

**What got done:**

- **Reference directory built as a cold-start handoff kit.**
  58 → 72 files, ~1.6 MB total. Covers: a top-level `REBUILD.md`
  walk-through (6 phases, zero knowledge → working custom stack);
  the master `FINDINGS.md` research log; protocol decodes
  (MQTT payload format, OTA bundle crypto envelope, Anker `/v3/hub/*`
  API, libflagship, PPPP); hardware docs (teardown, reassembly);
  recovery scripts (`revert_to_factory.sh` template, `adb_full_backup.sh`);
  SPL + emmc-loader toolchain; firmware-OTA fetch + decrypt helpers;
  Anker-cloud auth helper; MQTT broker deployment; backend-setup
  tooling; Anker's GPL Marlin patches with rebuild recipe; rebuilt
  firmware images documented (rootfs patches, FLASH v2 instructions);
  cold-start recovery guide `scripts/recovery/building-your-own-backup.md`
  with BOOT-pad soldering + USB-download-mode entry + partition capture.
- **Full privacy scrub of the reference directory.** 74 occurrences
  of printer-specific identifiers (SN, DUID, MAC, AesKey, 9 build-
  fingerprint sha256s, host IPs, capture timestamps) redacted across
  23 files via `/tmp/scrub_reference.py`. `SHA256SUMS` replaced with
  a template (fingerprints removed). `keys-provenance.md` rewritten
  as pure-structure: describes HOW keys flow through each exchange
  (OTA, MQTT, log) without ever naming a key value or pointing at a
  specific capture. FINDINGS §9 (printer identifiers) removed.
  Verified reference repos still untouched throughout.
- **`docs/design/large-print-streaming.md` added.** On-disk gzip
  streaming with indexed sync points, byte-offset → layer map,
  4 GiB jobs partition, per-job RAM ceiling <20 MiB regardless of
  file size. Supports jobs up to ~2 GiB.
- **`reference/estimates-and-uncertainties.md` added.** Captures
  DRAM / eMMC / rootfs budgets (rootfs is tight at ~3 MiB headroom;
  Tailscale ships as a feature-pack not baked into base image),
  hands-on vs elapsed time per phase, binary-size claims that
  aren't verified against real builds yet, 6 known-unknowns that
  could bite during implementation, deferred features by phase.
- **TO-DO.md next-steps section added.** Explicit N1..N7 sequence
  for implementation work; each item names where it lives, what
  it unblocks, and what it depends on.
- **Two new feedback memories saved:** `m5-boot-bridge-persistent.md`
  (1+2 bridged is compatible with normal boot — don't "fix" based
  on stale reassembly doc); `m5-power-cycle-wait-for-fans.md`
  (must wait for fans to fully stop before repowering, or USB
  enumeration stays borked).

**Current state as of end-of-session:**

- Phase 0 design: 100% complete.
- Phase-1 blockers: all 5 done.
- Phase-2 pre-decisions: all 3 done (LCD=LVGL, code-org=hexagonal, mobile=SwiftUI deferred).
- Backend reconciliation: 19 + 19a + 19b done; 19c + 19d pending.
- Zero commits anywhere; everything untracked.

**Next step for the next session:**

Begin **N1 — scaffold the Go agent** per `TO-DO.md §Next steps`.
Specifically:

1. Initialize `go.mod` with module path `custom-ankerm5/firmware` (or chosen path).
2. Create directory skeleton per `docs/go-plan/project-layout.md`:
   - `cmd/m5-{agent,sv,keyring,bootwatchdog,lcd}/main.go` stubs
   - `internal/{domain,ports,adapters,app}/` subpackages
   - `pkg/m5rpc/` to host codegen outputs
3. Write `internal/domain/state/machine.go` first — the 9-state
   machine is the smallest unit that exercises the pattern end-to-
   end. Include `state_test.go` with transition tests per
   `docs/design/state-machine.md`.
4. Generate Go types from `api/jsonrpc.schema.json` using
   `go-jsonschema` (per `api/README.md`) into `pkg/m5rpc/`.
5. Hello-world the agent: `cmd/m5-agent/main.go` → load config,
   construct an Agent via `internal/app/wiring.go`, call
   `agent.Run(ctx)`, print "ok."

That gets the hexagonal shape stamped out in real Go and establishes
the imports + testing conventions. Follow-on work (N2 Marlin
simulator, N3 driver, N4 hub + ws client) builds on this scaffold.

Alternative if the user prefers backend-first:
- **19c + 19d:** complete the Python backend's new modules
  (`backend/hub/` + `backend/events/` + `backend/push/`). The
  shared contract (19a) is done, so there's no blocker on this
  path either.

**Nothing committed.** The user controls every first commit across
all projects.

---

## 2026-12-11 — N1 scaffold + move into ankermake-m5-protocol

- Moved the project to `ankermake-m5-protocol/custom-firmware/{firmware,backend}`.
  The old `~/Projects/custom-ankerm5-*` siblings were deleted the same day.
- Replaced serial numbers, DUIDs, LAN addresses and local usernames with
  placeholders. Go module path is now `custom-ankerm5/firmware`.
- Built the state machine, the mid-print recovery decision and the `cmd/` entry
  points. Only `m5-agent` runs, and it stays offline: no adapters exist yet.
- Go 1.24 is installed in the `m5dev` distrobox, not on the host.

- Reviewed every doc and fixed contradictions; see the TO-DO change log.

- Recovered findings lost in the earlier copy, and worked out how Anker streams
  large prints.

- Chose storage B and vault V1; dropped the keyring daemon.
- N2 done: Marlin simulator in `tests/fakes/`, matched to real captures.
- 2026-12-11: query-only wire check on the live printer (no motion, no heat).
  Frame handling matched; command replies did not. Fixed: `M114` reports twice
  and is queued, `M105` adds its own `ok`, immediate commands reply after `ok`,
  a running `G28` is not counted in `+ringbuf`, 3 s report ignores `M155 S0`.
  Capture is now a replay test.
- 2026-12-11: unheated motion checks. Repeated identical move dropped (live).
  Pause is deaf until planned moves finish, then parks X10 Y0. `G4` >= 1 s
  never ends (`M2024` frees it); that wedged the board once. `M112` halts until
  power-cycled. Hub garbled output; printer now on direct USB. Captures in
  `reference/captures/marlin/*2026-12-11.txt`; simulator updated.
- 2026-12-11: N3 Marlin driver written (`internal/adapters/marlin/`), tested
  against the simulator plus a scripted board for recovery paths; 84%
  coverage, stable over repeated -race runs, MIPS build OK. Verified on the
  printer first that trailing spaces are harmless (the framer uses them to
  avoid repeat drops). Not yet run on the printer.

**Next step:** hardware smoke test of the N3 driver, then N4.

**Nothing committed.**

---

## 2026-12-12 — Marlin 2.1.3 port started; simulator corrected from the V3.1.25 binary

- Goal set by the user: port current Marlin to the M5 with the stock output,
  without risk to the printer; the porting guide is the end product. Plan and
  backout in `docs/marlin/replacement-firmware.md`; work in `custom-firmware/marlin/`.
- Read the V3.1.25 binary (`marlin/re/notes.md`). It differs from Anker's
  V3.0.75 source: +ringbuf counts planned moves; frames are checked against
  200 minus the queue (328 is reported); 128 planner blocks, 200-command
  queue; blocking-command list inverted; priority buffer of 10; park and
  return sequences with M204; junction deviation instead of classic jerk.
- Simulator corrected to match (unknown commands are queued, except M115);
  the whole motion capture now replays except the homing transcript.
- Driver: a frame refused for space is split, not resent unchanged (it could
  stall forever); blocking list updated.
- Port: M5 settings for 2.1.3 with sources, board and pins, host link and
  pause/stop. `tests/conformance` passes on the simulator and on a host
  build of the port.
