# Delivery roadmap

Phased so the printer is always usable, each phase ships independently,
and no step is irreversible.

## Versions

Everything before a good, working custom firmware is **0.x**, and changes as we
learn. **v1.00** is declared by the user when it is. "v1" elsewhere in these docs
means that release, unless it names a protocol or schema version.

## Phase 0 — Design (DONE)

- Project structure in this repo.
- All docs under `docs/`.
- Agreement on the architecture before writing any code.

**Exit criteria:** this folder's docs reviewed; `go-plan/project-layout.md`
reflects the agreed-on Go package layout.

## Phase 1 — Bring up `m5-agent` alongside Anker's stack

- `m5-agent` runs on the printer as a sibling to `maker_app_sample`
  — does NOT replace it yet.
- Opens `/dev/ttyS5` ONLY when `maker_app_sample` is not running
  (manual swap for development).
- Implements:
  - Marlin UART driver + `@...*CRC` wrapper
  - Minimal G-code sender with ringbuf-aware flow control
  - WS client to backend; bearer token auth over TLS
  - Status/telemetry push
- Backend adds WS endpoint for agent connections (parallel to the
  current MQTT path).

**Exit criteria:** `m5-agent` connects to backend, drives a 10×10 mm
test square on the live printer, reports position + temps live.

## Phase 2 — Camera + basic UI replacement

- V4L2 camera capture; frames to the backend over HTTPS.
- Backend serves MJPEG proxy to browsers on the LAN.
- Minimal LCD UI: status, current job, abort — in place of Anker's
  touchscreen UI, using LVGL in `m5-lcd`.
- Wi-Fi config (`wpa_supplicant` wrappers).

**Exit criteria:** Anker's `maker_app_sample` can be disabled; agent
+ custom LCD do the full user-facing job.

## Phase 3 — Slicer-direct REST + timelapse

- Backend exposes Moonraker-compatible endpoints: `/printer/info`,
  `/printer/objects/subscribe`, `/server/files/upload`, etc.
- PrusaSlicer / Cura / Orca can upload-and-print directly.
- Agent captures per-layer or interval frames; backend assembles
  timelapse mp4s and serves them.

**Exit criteria:** user slices in PrusaSlicer, clicks "upload", print
starts. mp4 timelapse available when print completes.

**Then: power-loss recovery.** Until it ships, a power cut ends the print.
Starting point: `../../reference/anker-print-streaming.md` and the power-fail
GPIO in `../../reference/hardware-notes.md`.

## Phase 4 — OTA

- Our OTA package format: gzipped tarball with manifest
  (`agent`, `lcd_assets`, `wifi_firmware_blob`, etc.), SHA-256 per
  entry, optional Ed25519 detached signature.
- Agent downloads, verifies, writes to inactive slot (ext4 or
  overlayfs), flips a boot pointer, reboots.
- Fallback: software boot watchdog (`m5-bootwatchdog`) — if new slot doesn't mark
  itself "OK" within N seconds post-boot, revert.

**Exit criteria:** backend can push an agent update that lands on the
printer without ADB involvement; rollback proven.

## Phase 5 — Mobile app + optional Tailscale/Headscale hook

- iOS app using the OpenAPI client codegen.
- Agent ships the Tailscale/Headscale self-register hook (see
  `docs/flows/vpn-register.md`) so users on either of those services
  get zero-touch tailnet enrollment. We do NOT ship a VPN, a profile
  generator, or a concentrator — remote access is BYO VPN.
- Push notifications via APNs — backend fans out events it sees on
  the WS from the agent.

**Exit criteria:** user installs iOS app; if they have Tailscale,
they paste an auth key into the printer's config and the printer
joins their tailnet; the app reaches the backend via whatever VPN
the user has arranged. No cloud account, no public web endpoint.

## Phase 6 — Fit-and-finish

- (Power-loss recovery moved up: right after Phase 3, slicer + timelapse)
- Multi-plate queue
- Print history + per-filament profiles
- Documentation + release bundle for other M5 owners (Tier A kit)

## Phase 7 (opt-in) — Marlin / Klipper work

- Only if a load-bearing feature demands it (input shaping, pressure
  advance). See `docs/marlin/diff-vs-upstream.md` for options.

## What this roadmap explicitly avoids

- Flag days. Every phase can ship on its own.
- Running ahead of what's testable on one physical printer.
- Writing speculative code for hardware we haven't prototyped.
