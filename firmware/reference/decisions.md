# Design decisions — locked choices with rationale

Append-only. Oldest entries first. When a decision is revisited and
changed, add a new entry noting the supersession — don't edit the old
one.

Links use `../docs/` where the full design doc lives. This file is a
decision index, not a replacement for the docs.

---

## 2026-12-08 — mlboot is never flashed by our OTA
**Decision:** The m5-agent OTA pipeline permanently excludes mlboot.
**Reason:** Bricking mlboot is a brick we can't recover without SPL +
BOOT-pad shorting + external host. That's a tier-A risk no feature
justifies.
**Where:** `../docs/ota/brick-vectors.md`, `../docs/ota/our-requirements.md`

## 2026-12-08 — Nozzle MCU flashing deferred to Phase 4+
**Decision:** The two-step UART relay that reflashes the nozzle MCU
is not in Phase 1-3 scope.
**Reason:** Nozzle brick is recoverable (nozzle is replaceable), but
the relay protocol adds surface area + a two-step state machine we
don't need yet.
**Where:** `../TO-DO.md` item #12

## 2026-12-08 — State machine: 9 fine-grained states
**Decision:** `offline / idle / heating / homing / leveling / printing
/ paused / cooling / error`. Explicit user-ack to leave error state;
cooling → idle at 50 °C hard threshold; status reads + preheat allowed
during motion.
**Reason:** Coarser state models force UI code to infer "what's safe
right now"; our state machine makes that explicit at the protocol
level. Dismiss gate (steppers off + queue drained) prevents
error-state overrides from hiding unsafe states.
**Where:** `../docs/design/state-machine.md`

## 2026-12-08 — Config format: all JSON; secrets via custom keyring daemon
**Decision:** `printer.json`, `wifi.json`, `trust.pem`, `tailscale.json`
in `/etc/m5-agent/`. Secrets sealed in `/etc/m5-agent/keyring/secrets.sealed`
via a custom `m5-keyring` daemon that implements the FreeDesktop Secret
Service dbus API. Sealed with
`HKDF-SHA256(STM32_UID || machine_id || eMMC_CID, "m5-keyring v1", "AES-256-GCM")`.
Only the agent writes config; user edits via WS → agent persists.
**Reason:** JSON is grep-/edit-/diff-friendly and codegen-friendly. A
proper dbus secret service lets the agent reuse standard libraries
rather than roll custom secret storage. Hardware-bound KDF means an
exfiltrated `secrets.sealed` doesn't open on another device.
**Where:** `../docs/design/config-schema.md`

## 2026-12-08 — Agent↔backend wire: JSON-RPC 2.0 via sourcegraph/jsonrpc2
**Decision:** WSS, JSON-RPC 2.0, Go lib `github.com/sourcegraph/jsonrpc2`.
Agent dials out (reconnect: 1→2→4→8→16→32→60s with 20% jitter).
WS for control only; media over HTTPS.
**Reason:** The three Go options for RPC-over-WS are all within 10%
runtime; sourcegraph/jsonrpc2 is the most ergonomic. Dial-out works
behind NAT without port-forwarding and is consistent with the no-ingress
invariant. Binary media over WS is awkward; HTTPS is simpler + cacheable.
**Where:** `../docs/design/ws-protocol.md`, `../api/jsonrpc.schema.json`

## 2026-12-08 — Boot + init: SysV + tiny Go supervisor (NOT systemd)
**Decision:** Buildroot SysV init stays; we add `m5-sv` (~100 LOC Go
supervisor) as a single `/etc/init.d/S65m5-sv`. `m5-bootwatchdog` runs
earlier at S60. `m5-lcd` is a 4th supervised service (added when we
locked LVGL). Boot-watchdog is pure software; u-boot bootcount is NOT
compiled into Anker's u-boot (verified by grep).
**Reason:** Rootfs budget. After stripping Anker userspace we have
~14-16 MiB headroom; systemd eats ~15-25 MiB. Go supervisor gives us
restart semantics + dependency graph for ~100 KB.
**Where:** `../docs/design/boot-and-services.md`

## 2026-12-08 — Push notifications: APNs+FCM (outbound) + optional MQTT republish
**Decision:** Backend stores events in sqlite + dials out to APNs/FCM
for urgent push (fatal errors, filament runout, nozzle disconnect, job
complete). Optional MQTT republish for Home Assistant integration.
Four severity levels: fatal / error / warning / info.
**Reason:** Backend buffer lets app catch up on missed events on
reopen; push lets urgent events reach a backgrounded phone (MQTT can't
reliably wake iOS). MQTT republish is optional because the primary
channel (APNs/FCM) doesn't need it.
**Where:** `../docs/design/errors.md`

## 2026-12-08 — Zero ingress from the public internet (invariant)
**Decision:** Neither printer nor backend accepts inbound connections
from the public internet. No port-forward, no UPnP, no "expose"
toggle, no admin override. If a feature needs ingress (e.g. push-wake
from backend → agent), it arrives via the user's own VPN/tailnet —
never via a public IP route.
**Reason:** Right-to-repair goal is self-hosted, user-controlled.
Public ingress means a user's printer is reachable by anyone
scanning their IP. Also: our backend never calls home (outbound to
APNs/FCM is the sole exception, and that's to a well-known third
party, not to our infrastructure).
**Where:** `../docs/security/tls-and-vpn.md` §Network invariants (rules 1–6)

## 2026-12-08 — LCD toolkit: LVGL (C) in a separate m5-lcd process
**Decision:** LVGL vendored in C; `cmd/m5-lcd/` is mostly C + a tiny
Go shim. Communicates with `m5-agent` over a Unix socket at
`/run/m5-agent/lcd.sock` using JSON frames (push/intent messages).
**Reason:** LVGL is the embedded 3D-printer-LCD standard; ~10-15 MB
RAM vs. 30-80 MB for pure-Go GUI libs. Separating the process means
cgo pain is isolated to one binary.
**Where:** `../docs/design/lcd-ipc.md`, `../docs/go-plan/project-layout.md`

## 2026-12-08 — Code org: hexagonal / ports-and-adapters
**Decision:** `internal/domain/` (pure), `internal/ports/` (interfaces),
`internal/adapters/` (concrete impls), `internal/app/` (wiring).
Interfaces are defined where they're consumed, not where they're
implemented. Every stateful component is a struct with `New(cfg)` +
`Run(ctx)` + public methods, running one goroutine per instance.
**Reason:** Lets the state machine be unit-tested in milliseconds
with no I/O. Lets adapters be swapped for simulators in CI. Matches
proven large Go codebases (Tailscale, syncthing).
**Where:** `../docs/go-plan/project-layout.md`, `../docs/go-plan/coding-style.md`

## 2026-12-08 — Mobile app: native SwiftUI first, Android deferred
**Decision:** iOS shipped first via native SwiftUI + URLSession
WebSocket + Codable types generated from `api/*`. Android follows
later with Jetpack Compose. No cross-platform framework.
**Reason:** Best UX + native push integration. The WS/REST surface
is SDK-agnostic (JSON-RPC 2.0 + OpenAPI), so mobile stack has no
effect on backend/agent. Two codebases eventually; one shared spec.
**Where:** `../TO-DO.md` Mobile section

## 2026-12-09 — Backend fork vs. evolve-in-place
**Decision:** Fork once (copy `ankermake-m5-backend/` → `custom-ankerm5-backend/`),
then evolve the fork. Original `ankermake-m5-backend` is read-only
reference going forward.
**Supersedes:** The initial reconciliation plan said "evolve in place"
— that was wrong for this user's workflow.
**Reason:** All `ankermake-m5-*` repos are pristine reference material.
Editing them corrupts the ability to diff stock vs. ours.
**Where:** `reference/repos.md`, memory `reference-repos-readonly.md`

## 2026-12-09 — Legacy mode gated by LEGACY_MODE env var (backend)
**Decision:** Anker-shape routers + MQTT bridge live under
`backend/legacy/*`. Mounted only when `settings.legacy_mode` is true.
Default: true in 0.x, false in 1.0, module removed in 2.0. Shared
`backend/state.py` cache feeds `/api/v1/printers` from whichever data
source is active (legacy bridge today, JSON-RPC hub in 19c).
**Reason:** Lets stock + custom printers coexist on one backend
during the transition. Single env flag = one deployment knob, not a
code fork.
**Where:** `../docs/backend-reconciliation.md`, `custom-ankerm5-backend/backend/{config,main,state}.py`

## 2026-12-09 — Canonical API contract at `api/jsonrpc.schema.json` + `api/openapi.yaml`
**Decision:** Two files in `custom-ankerm5-firmware/api/` are the
source of truth for all wire formats. Agent and backend codegen
bindings from them (Go: go-jsonschema + oapi-codegen; Python:
datamodel-codegen → pydantic v2; Swift: swift-openapi-generator).
Round-trip tested against 29 valid+invalid sample messages.
**Reason:** Prevents the Go/Python/Swift implementations from
drifting. CI gate `scripts/validate-api.py` fails the build on broken
schema refs.
**Where:** `../api/README.md`

## 2026-12-11 — Decide mid-print recovery before any Marlin handshake
**Decision:** After an agent restart mid-print, choose resume or abort using
read-only queries only. Resume goes `offline → printing/paused` directly.
**Reason:** Writing `M3003 V<n>` power-resets the nozzle MCU, which would ruin
a print that is still running.
**Where:** `../docs/design/state-machine.md` §Recovery, `../internal/domain/job/recovery.go`

## 2026-12-11 — Project lives in `ankermake-m5-protocol/custom-firmware/`
**Decision:** Firmware and backend are subfolders there.
**Supersedes:** the `~/Projects/custom-ankerm5-*` sibling layout. The rest of
`ankermake-m5-protocol` stays read-only.
**Reason:** One folder holds the full rebuild and the custom firmware.

## 2026-12-11 — `M3003` is the nozzle probe threshold; the agent only reads it
**Decision:** The handshake is a bare `M3003` read. The agent writes `V` only to
restore a value read from the same printer.
**Supersedes:** every earlier reference to `M3003 V` as a printer SKU.
**Reason:** Anker's GPL source defines `V` as the strain-gauge probe threshold.
A wrong value changes how hard the nozzle presses into the bed.
**Where:** `../docs/marlin/anker-custom-mcodes.md`

## 2026-12-11 — Scripts take device values from `M5_*` env vars only
**Decision:** No serial number, key, host or home path is hardcoded; keys are
never command-line arguments and never printed.
**Where:** `scripts/secrets-env.md`

## 2026-12-11 — OTA updates only what changed
**Decision:** Bundles list only changed components; nothing else is touched.
Usually that is our programs, in `/opt/m5/slot-{a,b}` on the data partition. The
kernel + rootfs slot is written only when the system image itself changes.
**Where:** `../docs/flows/ota-update.md`

## 2026-12-11 — Versioning: 0.x until the user declares v1.00
**Decision:** v1.00 is the first good, working custom firmware. No Marlin
flashing before it.
**Where:** `../docs/features/roadmap.md`

## 2026-12-11 — No dedicated jobs partition
**Decision:** Print files go in a folder on the existing data partition.
**Supersedes:** the 4 GiB jobs partition in `large-print-streaming.md`.
**Reason:** Anker does the same; a partition saves no RAM and repartitioning is
a brick risk.

## 2026-12-11 — Power-loss recovery follows slicer + timelapse
**Decision:** Until it ships, a power cut or Marlin reboot ends the print.

## 2026-12-11 — Print files: plain, in a folder, like Anker but checked
**Decision:** Sent compressed, unpacked and SHA-256 checked while downloading,
stored as plain G-code on the existing data partition.
**Supersedes:** gzip-on-disk with a sync-point index.
**Reason:** Resume is an exact, instant seek, and RAM use stays about 2.4 MB
whatever the file size.
**Where:** `../docs/design/storage-and-vault-options.md`

## 2026-12-11 — Secrets: a vault inside `m5-agent`
**Decision:** One AES-256-GCM file keyed to the SoC chip ID and eMMC ID.
**Supersedes:** the `m5-keyring` D-Bus daemon and its STM32_UID key.
**Reason:** Same protection, no extra space, and the STM32 ID cannot be read.

## 2026-12-13 — Cleared for the public stock-printer guide
**Decision:** Safe to publish, after an audit found no identifiers, keys,
usernames, home paths or addresses in them:
- the stock-firmware decode notes (`marlin/re/notes.md`,
  `firmware/docs/marlin/anker-custom-mcodes.md`) and the clean Marlin
  captures. They hold model-wide facts (board revision, firmware versions)
  and calibration numbers, nothing that identifies the owner;
- the SPL patch script (`scripts/emmc-loader/patch66.py`) and SPL sources
  (`scripts/emmc-loader/spl-source/*.c`): no embedded vendor bytes; they edit Ingenic's
  GPL-2.0+ u-boot 2014.04 SPL. `spl_jzsdhci.c` gets a GPL-2.0+ notice when
  copied (it has none);
- the OTA decryption method (next entry).
Never published: keys, `config.img`, dumps, decrypted or encrypted
firmware, raw captures and logs (each reader makes their own:
`captures-manifest.md`).
**Where:** `ankermaker-m5-open/ankermake-m5-decoding` (published 2026-12-18).

## 2026-12-13 — The OTA decryption method is published, the keys are not
**Decision:** The public stock-printer guide documents how OTA packages are
decrypted (the RSA unwrap of the package key, then AES-256-CBC), referring to
the keys the reader extracts from their own `config.img` in the earlier
backup steps. No key, key offset dump or decrypted firmware is published.
**Where:** `ankermaker-m5-open/ankermake-m5-decoding`; keys stay in each
reader's own `~/.m5-secrets/`.

## 2026-12-11 — Pause, resume and abort use Anker's M2022 / M2023 / M2024
**Decision:** The agent uses the board's own flow control instead of emulating it.
**Where:** `../docs/marlin/anker-custom-mcodes.md`
