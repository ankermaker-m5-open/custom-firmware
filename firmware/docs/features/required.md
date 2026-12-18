# Required feature matrix

These are the committed features. Everything else is backlog.

## P0 — ship without, no project

| Feature | Owner | Notes |
|---|---|---|
| **Boot and drive Marlin** | agent `adapters/marlin` | ASCII G-code wrapper, CRC, resend handling, M3xxx fluency |
| **Heat / print / abort a job** | agent `domain/job` + `app` | Load G-code from local file, feed to Marlin, respect ringbuf |
| **Jog / home / set temp** | agent `app` | Expose over WS to backend |
| **Status reporting** | agent telemetry | Temps, position, job progress → backend @ 1 Hz |
| **Camera MJPEG stream** | agent `adapters/camera` | V4L2 capture, MJPEG mux to backend |
| **LCD UI (basic)** | `m5-lcd` | Status / current job / abort button. Can be minimal for v1. |
| **OTA update** | agent `adapters/ota` | Our own package, dual-slot, rollback |
| **Wi-Fi join / config** | agent `adapters/wifi` | First-boot wizard; password in the vault |
| **TLS to backend** | agent `adapters/ws` | Bearer token over TLS against `trust.pem`; mTLS later |
| **Backend WS hub** | backend | Fan-out, auth, slicer API |

## P1 — fast-follow, within weeks of P0

| Feature | Notes |
|---|---|
| **Moonraker-compatible API in backend** | Enables PrusaSlicer/Orca/Cura direct-upload |
| **Timelapse (interval + per-layer)** | Agent captures frames; backend assembles |
| **Mobile app (iOS first)** | Paired via backend bearer token; reaches backend via the user's own VPN |
| **Tailscale/Headscale self-register hook** | Optional; auth-key based; see `docs/flows/vpn-register.md`. Zero-config for the common VPN case |
| **Web UI (Fluidd or in-house SPA)** | Served from backend on LAN |
| **Power-loss recovery** | Right after slicer upload + timelapse. Until then a power cut ends the print |
| **Firmware rollback UX** | Backend holds previous bundle; one-click rollback |
| **Config profiles (per-filament)** | Nozzle temp, bed temp, retraction — stored backend-side |

## P2 — "quality of life" + "catch up to Bambu"

| Feature | Notes |
|---|---|
| **Spaghetti / failure AI** | Small on-device model; pause on detection |
| **Automatic input-shaping calibration** | Only if we fork Marlin or move to Klipper — see Marlin docs |
| **Multi-plate queue** | Queue of jobs; between jobs, backend prompts via mobile |
| **Print history + stats** | Job log, filament usage, cumulative hours |
| **Scheduled prints** | Trigger a job at a time; useful with per-day quiet hours |
| **Multiple printer support in one backend** | Core data model assumes 1:N from day 1 |

## P3 — speculative, hardware-dependent

- Accelerometer-based resonance tuning (requires board mod)
- AMS / multi-filament (requires hardware)
- Load-cell probing (hardware swap in hotend)
- Chamber heating (no hardware)

## What we DO NOT build

- An Anker-cloud-shaped SaaS. Backend is single-tenant, LAN-first.
- Account federation. One admin per deployment.
- A slicer. We expose the Moonraker API and let real slicers slice.
- An app store app. Our iOS app ships via TestFlight / sideload.

## Acceptance criteria shape (P0)

For "P0 done" we need all of:

1. Flash `m5-agent` to the Linux SoC; no Anker binary runs.
2. Printer boots, joins Wi-Fi, LCD shows "ready", registers with backend.
3. Backend has a REST endpoint: `POST /api/v1/jobs/upload`, then `job.start`, → print
   starts.
4. Camera MJPEG visible in a browser on the LAN.
5. OTA from backend: new bundle appears, printer installs it, reboots
   into it, falls back if boot fails.
6. Mobile app over VPN sees the printer's state + camera + can abort
   the job.

No cloud. No pinned cert dance. No AES-wrapped MQTT. Clean TLS +
bearer token across the board.
