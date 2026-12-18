# Architecture — one page

## Deployment topology

```
┌──────────────────────────────────────── home LAN ────────────────────────────────────────┐
│                                                                                           │
│  AnkerMake M5 (printer)                      Home server (NAS / Pi / mini-PC)             │
│  ┌─────────────────────────┐                 ┌─────────────────────────────┐              │
│  │ Linux SoC (Ingenic X2000)│   wifi         │ custom-firmware/backend      │              │
│  │                          │◄──────LAN─────►│  ┌───────────────────────┐  │              │
│  │ ┌──────────────────────┐ │   TLS (WSS)    │  │ WebSocket hub         │  │              │
│  │ │ m5-agent (Go)        │ │                │  │ REST slicer API       │  │              │
│  │ │  - Marlin driver     │ │                │  │ VPN entry (WG endpoint│  │              │
│  │ │  - m5-lcd (LVGL UI)  │ │                │  │  if we host our own)  │  │              │
│  │ │  - Camera + timelapse│ │                │  │ OTA endpoint          │  │              │
│  │ │  - OTA installer     │ │                │  │ Timelapse store       │  │              │
│  │ │  - WS client → hub   │ │                │  └───────────────────────┘  │              │
│  │ └──────────────────────┘ │                └─────────────────────────────┘              │
│  │          │               │                        ▲                                     │
│  │    UART 1Mbaud           │                        │ REST (LAN only)                     │
│  │          ▼               │                        │                                     │
│  │ ┌──────────────────────┐ │                 ┌──────┴──────┐                              │
│  │ │ STM32 Marlin board   │ │                 │   Slicer    │   (PrusaSlicer / Cura /     │
│  │ │  (custom G-code set) │ │                 │             │    Orca / Mainsail)         │
│  │ │  (we don't rewrite   │ │                 └─────────────┘                              │
│  │ │   this now)          │ │                                                              │
│  │ │        │             │ │                                                              │
│  │ │  UART  ▼             │ │                                                              │
│  │ │  Nozzle MCU          │ │                                                              │
│  │ └──────────────────────┘ │                                                              │
│  └─────────────────────────┘                                                              │
└───────────────────────────────────────────────────────────────────────────────────────────┘
                                   ▲
                                   │ user-owned VPN
                                   │ (WireGuard / Tailscale / Headscale / nothing — their
                                   │  problem, not ours; agent has one optional hook to
                                   │  self-register with Tailscale/Headscale via auth key)
                                   │
                              ┌────┴────┐
                              │ iOS app │   (remote access; no public web endpoint
                              │         │    exposed from the home network)
                              └─────────┘
```

## Key design decisions

0. **Zero ingress from the public internet. Ever.** Neither the
   printer nor the backend accepts inbound connections originating on
   the public internet. Not via port-forward, not via UPnP, not via
   any admin toggle. **If a feature needs ingress, it arrives via
   the user's own VPN or tailnet, not a public IP route.** Every
   piece of connectivity below is consistent with this invariant.
   See `docs/security/tls-and-vpn.md §Network invariants` for the
   full rule set.
1. **One agent per printer, talks only to one backend.** No direct
   printer↔app path. Simplifies auth, auditing, and firmware updates.
   Agent dials out to backend (WSS). Backend never dials in.
2. **Backend lives on the user's LAN.** Not us, not Anker. The
   backend's only outbound public-internet destinations are
   Apple APNs + Google FCM (push notifications) — one-way, with the
   phone being where delivery lands, not back into our network.
3. **Slicers and apps talk to the backend, not the printer.** Backend
   fans out. One API surface to version.
4. **BYO VPN for remote.** Users who want remote access bring their
   own VPN (WireGuard, Tailscale/Headscale, OpenVPN, ZeroTier, …).
   The agent has one optional hook: self-register with Tailscale/
   Headscale via an auth key the user provides. That's **egress
   enrollment, not ingress**. See `flows/vpn-register.md`.
5. **Dual-slot OTA preserved.** Our installer uses the same A/B scheme
   as Anker. We also preserve the recovery blobs in
   `unmodified-backup/`.

## Primary data flows (link to details)

| Flow                        | Doc                           |
|-----------------------------|-------------------------------|
| Slicer uploads a print      | [`flows/print-job.md`]        |
| OTA update                  | [`flows/ota-update.md`]       |
| Camera MJPEG + still        | [`flows/camera-stream.md`]    |
| Slicer drives printer live  | [`flows/slicer-direct.md`]    |
| Timelapse recording         | [`flows/timelapse.md`]        |
| Mobile app connection       | [`flows/mobile-vpn.md`]       |
| Tailscale/Headscale join    | [`flows/vpn-register.md`]     |

## Hardware we're bound by

- **Ingenic X2000** MIPS32r2 little-endian, FPU, 128 MiB DRAM (72 MiB usable by
  Linux), 8 GiB eMMC. Details: `../reference/hardware-notes.md`.
- **STM32F407VGT6 (Marlin board):** connected to the SoC on `/dev/ttyS5`
  at 1 Mbaud. Plain-ASCII Marlin G-code wrapped as `@COMMAND*CRC16`.
- **Nozzle MCU:** smaller STM32 behind the Marlin board; flashed via
  the Marlin UART gateway.
- **Camera:** OV/SC301 MIPI sensor, exposed via V4L2 (`/dev/video0`).
- **Touchscreen:** ILI6485 panel + capacitive touch via dbus.
- **Wi-Fi:** Broadcom module via `bcm_wifi` kernel modules +
  `wpa_supplicant`.
