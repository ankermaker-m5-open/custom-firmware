# Estimates + uncertainties + future considerations

Where the project's sizing/time estimates sit today, where they
could be wrong, and what's currently deferred. Read before any
decision that depends on one of these numbers.

Update append-only when evidence sharpens an estimate or a new
uncertainty surfaces.

---

## Hardware budgets — the hard numbers

| Resource | Capacity | Stock uses | Our target | Headroom |
|---|---|---|---|---|
| **RAM usable by Linux** | 72 MiB (of 128; 28 reserved for camera) | ~25 MiB (47 MiB still available) | ~17 MiB (agent + LCD) | ~50 MiB |
| **eMMC total** | ~7.28 GiB (8 GiB raw) | ~500 MiB userspace + 7 GiB `/usr/data` | same shape | — |
| **Rootfs slot**| 64 MiB × 2 slots   | ~59 MiB used | ~61 MiB (with 3 MiB headroom; see below) | ~3 MiB |
| **Job folder** (no partition) | ~6.7 GiB free on `/usr/data` | n/a  | multi-job + timelapse frames | plenty |
| **MIPS CPU**    | Ingenic X2000 @ 1.2 GHz | ~15% average | expect similar — hexagonal Go is CPU-light | — |

### Rootfs budget — the tight one

**Confirmed fit** (`docs/design/boot-and-services.md`):
- Buildroot base + kernel modules: ~45 MiB
- m5-sv (supervisor):               ~100 KB
- m5-agent (Go, stripped):          ~10 MiB
- m5-lcd (C + LVGL):                ~2 MiB
- m5-bootwatchdog:                  ~500 KB
- **Subtotal:                       ~61 MiB** (3 MiB headroom in a 64 MiB partition)

**Where this estimate is uncertain:**

- **m5-agent binary size is a guess.** Go binaries vary widely with
  imports. A naive build with `-ldflags='-s -w'` could come in at
  8-15 MiB. UPX compression brings this to 4-6 MiB, but UPX has
  startup-time cost (~200ms). Decision pending the first real build.
- **Buildroot kernel size assumes current config.** If we add
  kernel modules (e.g. for additional USB devices, new filesystems),
  rootfs size grows.
- **Tailscale binaries (optional) don't fit** in the base rootfs.
  Default plan: ship `tailscaled` as a `/usr/data` feature pack
  loaded by the agent at runtime, not baked into the base image.

**What happens if we overflow 64 MiB:**

1. Smallest fix: strip more unused files from the Buildroot base
   (uninstall packages we don't need).
2. Medium fix: UPX-compress our Go binaries. Saves 30-40%.
(Not an option: repartitioning the eMMC.)

Since 2026-12-11 our programs live on the data partition, so this is unlikely to
bite.

### DRAM runtime budget

**Agent steady state: <20 MiB per print job** including the gcode
streamer (`docs/design/large-print-streaming.md`). Grand total with
fixed overhead ~17-20 MiB.

**Where this is uncertain:**

- LVGL double-buffered framebuffer: stated ~10-15 MiB. If we pick
  a higher resolution or more layers for animations, could grow.
- Camera MJPEG ringbuffer: scales with retention. Default 30s of
  frames at 720p ≈ 15 MiB. Documented but not firm yet.
- If multiple app WS clients subscribe to `event.telemetry`, the
  fan-out doesn't materially grow RAM (same event, N send queues
  at 32 slots each, bounded).

---

## Time budgets — session hours vs. elapsed

| Step | Hands-on | Elapsed | Notes |
|---|---|---|---|
| Teardown + BOOT solder | 1-2 h | 1-2 h | fine soldering; one small bridge |
| Phase 0 (capture pristine) | 1 h setup | **2-4 h** | SPL + Python reads ~5.5 MiB/power-cycle; rootfs is 64 MiB = ~12 cycles unattended |
| Phase 1 (first-root flash) | 0.5 h | **~1.5 h** | SPL write is ~80 min continuous; need the BOOT bridge held |
| Phase 2 (OTA decode) | 0.5 h | 1 h | mostly waiting on cloud download |
| Phase 3 (MQTT redirect)  | 0.5 h | 1 h | including cert generation |
| Phase 4 (backend up)     | 0.5 h | 1 h | docker + config |
| **Total**                 | **~5 h** | **~10 h** | Most elapsed time is waiting on unattended flashes |

**Where this is uncertain:**

- **First-time soldering of BOOT lands can take much longer** (~2 h
  for a novice; ~15 min for someone who solders often). The teardown
  doc assumes the latter; the first time will be slower.
- **USB re-enumeration quirks** can add 10-30 min to any phase if
  the host has driver issues (dmesg `-32` failures; usually fixable
  by waiting-for-fans and/or switching USB ports).
- **Python toolchain install** on a fresh machine: ~30 min including
  the ingenic-usbboot build. Not in the table above.

---

## Binary sizes — where to look when planning

### Agent binary (Go, MIPS-LE, stripped)

- With `CGO_ENABLED=0` + `-trimpath -ldflags='-s -w'`: expected 8-12 MiB
- With UPX --best: expected 4-6 MiB (startup penalty ~200ms)
- Unstripped debug build: could hit 25-30 MiB; never deploy this

Not sized against reality yet (code hasn't been written). First
scaffold will tell us.

### LCD binary (C + LVGL + Go shim)

- LVGL statically linked: ~700 KB
- Our C code + Go shim: ~1.3 MiB
- Stripped: ~2 MiB total
- UPX doesn't help much on mixed-link binaries

### Backend container (Python FastAPI)

- Python 3.12 + deps: ~400 MiB image
- Our code: ~1 MiB
- Not tightly budgeted; runs on home server with more RAM than
  the printer.

---

## Features currently deferred — "future considerations"

### Phase 1 (current) — committed scope

- Agent scaffolding (Go, hexagonal, 4 cmd binaries)
- JSON-RPC 2.0 WSS protocol
- Secret vault inside m5-agent
- Boot + SysV + Go supervisor
- Errors + severity ladder + push stack

### Phase 2 — next, mostly designed

- **LCD UI** — wireframes still needed; LVGL framework locked
- **Wi-Fi provisioning flow** — captive portal AP vs. QR scan vs.
  LCD entry; decision pending
- **Marlin driver internal control flow** — hexagonal lives in
  `internal/adapters/marlin/`; design implicit; needs a Marlin
  simulator for CI
- **Large-print streaming** — design done (`docs/design/large-print-streaming.md`),
  lands with the agent scaffold

### Phase 3 — slicer + timelapse polish

- Moonraker API v1 subset selection — which endpoints Day 1
- Filament profile schema — agent-side vs. backend-side state
- Timelapse slicer post-processor — the `;TIMELAPSE_FRAME` injector

### Phase 4+ — advanced

- Nozzle MCU reflashing — Marlin→boot→nozzle relay, two-step state
  machine. Deferred because nozzle brick is recoverable (swap) but
  the relay protocol adds surface area we don't need yet.
- Multi-printer support — one backend serving N printers. Needs a
  per-SN data model update.
- Multi-user roles — admin/operator/viewer permissions. Needs real
  OAuth2 instead of shared bearer tokens.
- Observability — metrics the agent emits; dashboards

### Phase 5+ — long horizon

- mTLS between agent and backend (Option A in `docs/security/tls-and-vpn.md`)
- Factory reset / bulk-recovery workflow for fleet operators
- Marlin fork — our own Marlin tree with maintained patches (big
  undertaking; low priority since stock Marlin works)
- CI simulator — a Marlin sim speaking `GCP_CMD_*` for test coverage

### Explicit never — permanently out of scope

- Public web endpoint for the backend (zero-ingress invariant)
- mlboot modification via OTA (brick vector; `docs/ota/brick-vectors.md`)
- Shipping a VPN product ourselves (`docs/security/tls-and-vpn.md`
  §Network invariants rule 4)
- Any Anker-cloud integration

---

## Known unknowns

Things we haven't characterized yet that could bite:

1. **Vault key source** — assumes the SoC `CHIP_ID` eFuse is non-empty and
   unique. Not yet read on the printer.
2. **udev timing** at boot — the LCD backlight comes up pretty
   late in the stock boot. If our LCD process can't open `/dev/fb0`
   before the user presses something, UX suffers. Mitigation
   tentative: supervisor waits on `/dev/fb0` readiness.
3. **Stream recovery edge cases** — if the agent crashes mid-arc-
   command (G2/G3 are multi-parameter), resume-from-byte-offset
   might restart partway through an arc that Marlin has already
   partially executed. Requires either a full-arc alignment check
   or acceptance of a small scar.
4. **OTA bundle max size** — current agent plan can download an
   arbitrary-size bundle, but Ed25519 signature verification
   requires the whole bundle on disk. The data partition can
   serve as scratch, but we haven't tested with a >100 MiB bundle.
5. **Large-print performance on the admin host side** — backend
   upload path builds a layer index at upload time (see
   `docs/design/large-print-streaming.md`). A 500 MiB gcode could
   take ~30 seconds to index, during which the upload HTTP request
   is blocked. Not benchmarked.
6. **Camera stream RAM scaling** — if multiple app WS clients
   subscribe simultaneously, the backend fans out. We haven't
   measured; may need a shared encoder.

---

## Where the design is likely to need another pass

- **State machine** — the error dismiss gate (steppers off + queue
  drained) may be too strict for some error recovery scenarios
  (e.g. filament runout where you WANT the hotend hot during
  recovery). May need per-fault relaxation of the gate.
- **Boot watchdog** — software-only watchdog (u-boot bootcount not
  available on this hardware). Doesn't catch "Linux kernel panic
  on new slot" → requires admin-host-side recovery. Residual risk
  we accepted; may want to revisit.
- **Mobile app push** — APNs/FCM dependency is the ONE outbound
  endpoint the backend hits. Some users may want push-off operation
  (no Apple/Google at all). Need an opt-out mode.

---

## Version

v1 — 2026-12-10.
