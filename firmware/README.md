# custom-firmware/firmware

A clean-sheet replacement for the Linux-side firmware on the AnkerMake
M5. Boots the same hardware, speaks to the same Marlin on the same
STM32 daughterboard, but every binary under `/usr/bin` is ours — no
Anker code, no Anker protocol, no Anker cloud.

**Status:** Phase 1 design done; agent scaffold and state machine in place.
Next step: `TO-DO.md` §Next steps.

## What we're building

A small set of services on the M5 Linux SoC: `m5-agent` (the main daemon),
`m5-lcd`, the `m5-sv` supervisor and `m5-bootwatchdog`.
Together they replace:

- `maker_app_sample`            → the main app binary
- `maker_app_daemon.sh`         → respawn watchdog (`m5-sv`)
- `libzzlog.so`                 → structured logging (`log/slog`)
- `libsecurity.so`              → TLS + whatever hashing we need (stdlib)
- `ak_wifi`                     → Wi-Fi management (`wpa_supplicant` + native config)
- `cs2p2p_*`                    → P2P SDK (gone — use VPN + direct LAN)
- `upgrade_app` + `upgrade_cmd` → OTA (our own package format)
- All `/v3/hub/*` HTTP cloud    → single-host backend on the local network
- Anker's MQTT broker usage     → direct WebSocket to backend

We keep:
- The Buildroot kernel + its drivers (SoC/LCD/camera/wifi kernel modules).
  Rebuilding the kernel is a separate, later project.
- The Marlin STM32 firmware (for now — see `docs/marlin/`). We don't
  rewire the board.
- The eMMC partition layout (dual-slot A/B).

## Goals

| # | Goal | Notes |
|---|---|---|
| 1 | OTA updates                                  | Our own package format, rollback-safe |
| 2 | Camera access                                | V4L2, MJPEG stream + raw frame grab |
| 3 | Slicer-direct REST API                       | Mainsail/Cura/PrusaSlicer upload → print |
| 4 | Secure TLS loop everywhere                   | Standard TLS, no cert pinning gymnastics |
| 5 | Mobile app via user-owned VPN                | No public web endpoint. We don't ship a VPN; printer has one optional Tailscale/Headscale self-register hook |
| 6 | Camera timelapses                            | Per-layer or interval; frames uploaded, backend builds the mp4 |
| 7 | Wi-Fi controllable                           | Printer joins LAN; no cloud required to use it |
| 8 | Handle all Anker Marlin custom G-codes       | Full M3xxx / M2xxx compatibility (see `docs/marlin/`) |
| 9 | No hardware mods                             | Software-only. Same board, same cables |

## Non-goals (for now)

- Replace the Marlin firmware on the STM32. We talk to Anker's existing
  Marlin fork; a port of upstream Marlin + the nozzle MCU protocol is a
  separate project.
- Replace the kernel.
- Compete with Anker's cloud. The design is explicitly LAN+VPN, not SaaS.

## Where to start reading

1. `docs/architecture.md`              — one-pager with the whole system
2. `docs/features/required.md`         — the feature matrix we're committing to
3. `docs/flows/`                       — end-to-end sequence diagrams
4. `docs/marlin/anker-custom-mcodes.md`— catalog of Anker's Marlin additions
5. `docs/features/competitors.md`      — features from Bambu/Prusa/Creality/etc.
6. `docs/security/tls-and-vpn.md`      — trust model
7. `docs/linux-side/anker-binaries-inventory.md` — what's being deleted
8. `docs/go-plan/project-layout.md`    — proposed Go package tree

## Companion projects

- `ankermake-m5`         — printer-side firmware mods + flashing (the bootstrap)
- `ankermake-m5-mqtt`    — legacy MQTT broker (will be deprecated by this project)
- `../backend`           — our backend, forked from `ankermake-m5-backend`
