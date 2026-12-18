# Flow: OTA update

**A bundle contains only what changed, and the agent touches only what the
bundle contains** (decided 2026-12-11). Most updates are our own programs:

| Tier | Contains | Written to | Rollback |
|---|---|---|---|
| **Programs** (the usual case) | any of our binaries + assets | idle `/opt/m5/slot-{a,b}` on the data partition | flip the `active` symlink |
| **System image** (rare) | kernel + rootfs | idle eMMC slot | flip the `ota` pointer |

Marlin is not updated before v1.00. mlboot is never updated. The rest of this
page describes the programs tier; `../ota/our-requirements.md` covers the system
tier.

Replaces Anker's upgrade pipeline. No signing dance, no RSA session
keys, no proprietary ota_update.in format.

```
┌──────────┐                                 ┌──────────┐                  ┌──────────┐
│  dev     │                                 │ backend  │                  │  agent   │
│ laptop   │                                 │          │                  │(printer) │
└────┬─────┘                                 └────┬─────┘                  └────┬─────┘
     │                                             │                              │
     │ POST /firmware/upload (multipart)           │                              │
     │  file: m5-agent.vX.Y.Z.tgz                  │                              │
     │  sig:  m5-agent.vX.Y.Z.tgz.sig              │                              │
     │─────────────────────────────────────────── ►│                              │
     │                                             │ store in firmware_store/     │
     │                                             │                              │
     │ POST /firmware/deploy                       │                              │
     │  {printer_sn, version, mode: "rollout"}     │                              │
     │─────────────────────────────────────────── ►│                              │
     │                                             │                              │
     │                                             │ WS: ota.start_update             │
     │                                             │  {bundle_url, sha256, sig}    │
     │                                             │─────────────────────────────►│
     │                                             │                              │ if auto-accept
     │                                             │                              │ or user tap on LCD:
     │                                             │                              │ GET <url> (TLS)
     │                                             │                              │ verify sha256
     │                                             │                              │ verify ed25519 sig
     │                                             │                              │ untar to inactive slot
     │                                             │                              │ atomic switch:
     │                                             │                              │   /active-slot symlink
     │                                             │                              │   write boot-ok marker
     │                                             │                              │   reboot
     │                                             │                              │
     │                                             │ WS: close (reboot)           │
     │                                             │ ◄────────────────────────────│
     │                                             │                              │
     │                                             │     ... agent restarts ...    │
     │                                             │                              │
     │                                             │ WS: reconnect, hello         │
     │                                             │ ◄────────────────────────────│
     │                                             │  version = vX.Y.Z            │
     │                                             │                              │
     │                                             │                              │ watchdog timer fires
     │                                             │                              │ after boot:
     │                                             │                              │   if OK: mark slot OK
     │                                             │                              │   if bad: next reboot
     │                                             │                              │     falls back
     │                                             │                              │
     │ GET /firmware/status/<sn>                   │                              │
     │◄─────────────────────────────────────────── │                              │
     │   {current: vX.Y.Z, pending: null,          │                              │
     │    history: [...], last_rollback: null}     │                              │
```

## Package format

```
m5-agent.vX.Y.Z.tgz
├── manifest.json        {version, build_time, components: [...], sha256s: {...}}
├── bin/
│   └── m5-agent, …      only the binaries that changed
├── lib/                 (optional) static assets, fonts, Lua UI layouts
├── wpa/                 (optional) updated wpa_supplicant blobs
└── postinstall.sh       (optional) runs once on boot into new slot
```

Signed with Ed25519 (detached `.sig`). Private key held by the release
operator; public key pinned on the agent.

## Slot layout

We re-use the eMMC's dual-slot concept but inside our own partition
(ext4). Alternatives:

- `/opt/m5/slot-a/` + `/opt/m5/slot-b/`, with `/opt/m5/active` symlink.
- Kept-simple: writes to inactive slot, atomic symlink swap, reboot.
- Boot script picks `active` + its manifest, exec's `bin/agent`.

Rollback = flip the symlink back + reboot. No eMMC reflash dance.

## What this replaces

- Anker's `upgrade_cmd` + `upgrade_app` + `ota_update.in` + signed zip +
  RSA-wrapped AES key. All gone. Just a tarball with a signature.
- Anker's `/v3/hub/ota/get_rom_version` polling. Backend pushes on the
  always-open WS instead.

## What this does NOT update

- Kernel / rootfs / Buildroot modules. Those come from the separate,
  rarer system-image tier. The agent OTA only
  updates userspace — same way a Linux desktop auto-updates browsers
  without touching the kernel.
- Marlin firmware on the STM32. If we start shipping Marlin updates,
  they go through the Marlin board's own OTA gateway (same route Anker
  uses) with a signed `marlin_firmware.bin` payload we build.
