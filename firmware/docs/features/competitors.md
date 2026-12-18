# What other printers do that we might want

Survey of recent-generation competitor features (2023–2026) relevant
to the M5's hardware capability + our LAN+VPN posture. Not everything
here is worth building; this is the menu.

## Reference printers

| Printer | Firmware stack | Notable features |
|---|---|---|
| **Bambu Lab X1 Carbon / P1S** | Proprietary RTOS + cloud | AMS multi-filament, lidar-based first-layer check, built-in camera + spaghetti AI, remote via Bambu cloud OR LAN-only mode |
| **Prusa MK4 / XL / Core One**  | Prusa-forked Marlin + Buddy (Linux) | Load-cell bed leveling, networkable via WiFi + PrusaConnect (optional), per-nozzle profiles, Input Shaping |
| **Creality K1 / K1 Max**       | Klipper (Mainsail/Fluidd) | Input shaping with accelerometer, native Klipper API, resonance comp, built-in AI camera |
| **Elegoo Neptune 4 Max**       | Klipper | Same Klipper benefits, 500 mm/s claims |
| **Qidi X-Plus 3 / X-Max 3**    | Klipper fork | Chamber heater + HEPA, Klipper web |
| **Voron 2.4 / Trident (DIY)**  | Klipper, community | Maximum configurability, benchmark for "good" quality |
| **Snapmaker Artisan / J1**     | Marlin fork + proprietary UI | Multi-tool (3D/laser/CNC), enclosed |

## Features worth copying (high ROI for us)

### Must-steal
- **Input shaping (via Klipper-style accelerometer calibration).**
  Reduces ghosting at speed. Not in Anker's Marlin. Blocked by Marlin
  firmware; implementable as Phase-2 Marlin fork OR as Klipper
  replacement.
- **Spaghetti / failure AI on the camera.** Pause on detection. We
  have a camera + a general-purpose CPU, so we can run a small model
  locally (tflite-micro / ONNX). Save the user a failed-print bill.
- **Per-slice timelapse (one frame per layer).** Universal feature,
  trivial given G-code annotations from the slicer + camera access.
- **Klipper-style REST + WebSocket API.** PrusaSlicer, Orca, Cura all
  have Klipper upload plugins. Supporting the Moonraker API shape
  would give us slicer compatibility for free.
- **Power loss recovery.** Save `print_position` + `z_offset` to a
  persistent file every N commands; on boot, prompt to resume. Not
  present in Anker.
- **Fluidd / Mainsail WebUI parity.** Browser UI available on the LAN
  without opening the mobile app. Our backend can serve a SPA that
  Fluidd fans would recognize.
- **Multi-plate queueing.** Multiple print jobs queued, print one
  then user swaps bed, next starts automatically.

### Nice-to-have
- **Filament profile with RFID (Bambu AMS-style).** Our M5 isn't
  wired for AMS; skip unless we wire one.
- **Chamber heater + control.** M5 has no chamber heater; moot.
- **HEPA/activated-carbon filter monitoring.** No hardware on the M5.
- **Live resonance tuning.** Needs an accelerometer. Could add one to
  the toolhead via the Linux SoC's GPIO/I2C. Future hardware mod.
- **Load-cell nozzle probing (Prusa MK4 style).** Hardware swap on the
  hotend. Future.

### No value / against our model
- **Printer-owned cloud account.** Opposite of our design.
- **Vendor-run notification broker.** We push through APNs/FCM directly
  from the user's backend, outbound only (`../design/errors.md`).

## Protocol compatibility targets

Rather than invent a new slicer API, align with what exists:

- **Moonraker (Klipper's HTTP+WS API)** — supported by PrusaSlicer,
  OrcaSlicer, Cura (via plugin), SuperSlicer. If `m5-backend` or
  `m5-agent` speaks Moonraker, slicers "just work".
- **OctoPrint REST API** — more legacy but still ubiquitous. Less
  important if we do Moonraker; also fine to do both.
- **Prusa Link API** — PrusaSlicer's native. Lower priority.

Recommendation: **Moonraker first**, OctoPrint-compatible endpoints
as a thin adapter if demand appears.

## UI: what browsers/apps expect from a modern printer

- SPA with status + G-code jog + file manager + console + webcam.
  Mainsail and Fluidd are the two references. Both are open source.
  We could ship Fluidd as the "web console" served by our backend
  with Moonraker-compat behind it. Zero UI code on our side for v1.
- Mobile app surface: the same Moonraker API lets third-party apps
  like Mobileraker and OctoApp work.

## Security posture of competitors

| Printer           | Default security | Notes |
|---|---|---|
| Bambu             | Password + cloud  | LAN-only mode optional, still weak LAN auth |
| Prusa             | Optional cert PIN | PrusaLink has API key; not pinned |
| Klipper/Moonraker | API key optional  | Historically wide-open on LAN; now trusted-clients config |
| Creality K1       | Weak default      | SSH root default creds, hardcoded keys |

Our bar: **no API without auth**, **no API on public IPs**, **TLS
terminated at the backend by default**, **VPN for remote**. Stricter
than any shipping consumer printer.
