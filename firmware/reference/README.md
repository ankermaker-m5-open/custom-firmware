# Reference — session handoff kit + reverse-engineering findings

Everything a fresh Claude (or a future me) needs to continue the
custom AnkerMake M5 firmware + backend work without re-deriving
anything from scratch.

**This directory is the source of truth for reverse-engineering
findings.** Design docs for the *new* system live in `../docs/`;
this directory holds what we learned about Anker's *existing* system
and the captured artifacts that prove it.

## How to use this directory

1. **Brand new? Start with [`REBUILD.md`](REBUILD.md)** — the linear
   zero-knowledge walk-through from "I own an M5" to "custom stack
   running." Points at every other doc in order.
2. Resuming after a break? `session-log.md` is the running changelog
   of what each session accomplished + where to pick up next.
3. Need a specific protocol/format? Grep this directory. Every
   decoded protocol has its own short doc.
4. Need the full timeline + rationale? `FINDINGS.md` is 60 KB of
   dated session notes walking from "USB download mode confirmed" to
   "first modified boot works."
5. Confused about which repo is which? `repos.md`.

## File index — what each file is

### Start here (cold-start walk-through)

| File | Purpose |
|---|---|
| [`REBUILD.md`](REBUILD.md) | **The linear zero-knowledge walk-through.** Six phases from opening the printer through setting up the backend; points at every other doc in order. Read this first. |
| [`prerequisites-install.md`](prerequisites-install.md) | Environment setup — package install, Python deps, `ingenic-usbboot` build, u-boot source + patches, optional `ankermake-m5-protocol` install, smoke tests. Do this BEFORE Phase 0. |
| [`estimates-and-uncertainties.md`](estimates-and-uncertainties.md) | Current size + time budgets; known unknowns; deferred features. Read before any sizing decision. |

### Running state (update at end of every session)

| File | Purpose |
|---|---|
| `session-log.md`    | Append-only log: what each session did + the next-step marker |
| `repos.md`          | Related public repositories and your own private working folders |
| `decisions.md`      | Append-only log of locked design decisions with rationale |
| `captures-manifest.md` | The big binary artifacts (SPL region, eMMC slices, firmware images, recovery blobs): what each is and how to make it from your own printer. None are in the repository. |
| `keys-provenance.md` | Where recovered keys come from + where they live. **No key material.** |

### Reverse-engineering findings (the "what we know")

| File | Source | Content |
|---|---|---|
| `FINDINGS.md`                    | the author's research log                                                                               | **Master running log of everything we learned.** ~60 KB, dated entries. The one file to read if you read nothing else. |
| `ankermake-m5-overview.md`       | the author's research overview                                                                         | Overview of the eMMC-read + key-recovery project, the hardware setup, and the current live tooling locations |

### Protocols (how Anker's wire formats work)

| File | Source | Content |
|---|---|---|
| `mqtt-payload-format.md`         | the author's MQTT broker notes                                                   | AES-256-CBC static-IV codec, 64 B plaintext header, key provenance, commandType catalog |
| `spec-mqtt.stf`                  | from [`ankermake-m5-protocol`](https://github.com/Ankermgmt/ankermake-m5-protocol) `specification/mqtt.stf`             | Formal structure definition for MQTT messages |
| `spec-pppp.stf`                  | from [`ankermake-m5-protocol`](https://github.com/Ankermgmt/ankermake-m5-protocol) `specification/pppp.stf`             | Formal structure definition for the P2P (PPPP) protocol |
| `../../backend/docs/` | — | Anker-shape OTA crypto envelope, `/v3/hub/*` printer API, legacy app API and app design notes (merged there 2026-12-11) |

### Hardware + firmware access

| File | Source | Content |
|---|---|---|
| `hardware-notes.md`   | recovered from session notes 2026-12-11 | Parts, RAM map, eMMC partitions, voltages + test points, UART, download-mode tips |
| `usb-boot-protocol.md` | recovered from session notes 2026-12-11 | X2000 ROM USB commands, SPL mailbox + stages, eMMC bring-up facts |
| `fast-reflash.md`     | recovered from session notes 2026-12-11 | ~15 s system reflash over adb |
| `anker-print-streaming.md` | disassembly 2026-12-11 | How Anker streams and resumes large prints |
| `captures/`           | recovered from a temp folder 2026-12-11 | Raw Marlin probe output + `M503` dump |
| `teardown-and-uart.md`           | from [`ankermake-m5-protocol`](https://github.com/Ankermgmt/ankermake-m5-protocol) `documentation/firmware/teardown-and-uart-console.md` | How to open the printer, debug UART pinout, limitations |
| `reassembly.md`                  | from [`ankermake-m5-protocol`](https://github.com/Ankermgmt/ankermake-m5-protocol) `documentation/firmware/reassembly.md`  | How to put the printer back together. Corrected here for the 1+2 bridge and the fan wait. |
| `firmware-mods-overview.md`      | from [`ankermake-m5-protocol`](https://github.com/Ankermgmt/ankermake-m5-protocol) `documentation/firmware/README.md`      | Overview of the (stock-shape) firmware modification pipeline |

### Rebuilt firmware images (what we flashed)

| File | Source | Content |
|---|---|---|
| `firmware-images/README.md`                    | NEW (indexes this subdir) | What each file is + the three-patch reproducible build recipe |
| `firmware-images/pristine-README.md`           | the author's rootfs build notes   | Byte-perfect description of the pristine captures (partition sizes, LBAs, sha256s) |
| `firmware-images/modified-README.md`           | the author's rootfs build notes   | The three patches (upgrade_app RSA bypass, S90usb always-on, S22override_mqtt_cert) + mksquashfs params |
| `firmware-images/FLASH_v2_INSTRUCTIONS.md`     | the author's rootfs build notes | Operator walkthrough to flash the v2 rootfs via the SPL writer |
| `firmware-images/rootfs_patches/S22override_mqtt_cert` | copy of source | New init.d script for persistent MQTT cert override |
| `firmware-images/rootfs_patches/etc/init.d/S90usb`     | copy of source | Patched init script for always-on adbd |
| `firmware-images/_gen_adb_keypair.py`          | the author's rootfs build notes | ADB keypair generator (NOT the keys themselves — regenerate per device) |

**The 62 MiB build outputs are not in the repository.** Build them from this recipe and your own pristine `rootfs2.img` (`captures-manifest.md`); each printer gets its own ADB keypair anyway.

### Infra + ops

| File | Source | Content |
|---|---|---|
| `mqtt-persistence-reflash.md`    | the author's MQTT broker notes | How Phase-3 MQTT redirect survives a reflash |
| `mqtt-persistence-systemd.md`    | the author's MQTT broker notes | systemd-side persistence for the local broker |
| `mqtt-broker-setup.md`           | condensed from the author's MQTT broker notes | Broker quick start, real certificates, topic list |
| `mqtt-broker-troubleshooting.md` | the author's MQTT broker notes | Common problems + fixes with the local broker setup |

### Scripts (`scripts/`)

Everything needed to restore, re-capture, or set up the reference
state. See [`scripts/README.md`](scripts/README.md) for the full
operator manual. **One-time setup:** capture your printer's
`config.img` + pristine blobs, then run
[`scripts/populate-secrets.sh`](scripts/populate-secrets.sh) to
extract RSA keys + identity + sha256s into `~/.m5-env`. Full flow
in [`scripts/secrets-env.md`](scripts/secrets-env.md).

| Subdir | Purpose |
|---|---|
| `scripts/recovery/`      | Factory restore + **`building-your-own-backup.md`**: full guide to capturing recovery blobs on any M5 (BOOT-pad soldering, USB-download-mode, partition captures, key extraction) |
| `scripts/capture/`       | Make a new reference backup (`adb_full_backup.sh`) |
| `scripts/emmc-loader/`   | USB-download-mode eMMC I/O — SPL + Python host (`pyread`, `pyflash`, `patch66`, …) |
| `scripts/firmware-ota/`  | Anker OTA fetch + decrypt (`fetch_firmware`, `decrypt_firmware`) |
| `scripts/mqtt-setup/`    | Local Mosquitto deployment + printer cert redirect |
| `scripts/analysis/`      | Protocol decoders + probes with no live-hardware dependency |

**Runnable from here** after `source ~/.m5-env`; see `scripts/secrets-env.md`.

## What you make yourself (not in the repository)

- **The patched SPL binary:** build it from `scripts/emmc-loader/spl-source/`
  and `scripts/emmc-loader/patch66.py` (`captures-manifest.md`, "SPL build").
- **eMMC captures and logs:** read them from your own printer
  (`scripts/recovery/building-your-own-backup.md`); `captures-manifest.md`
  lists each one and where the scripts expect it (`$M5_RESEARCH`).
- **Factory recovery blobs** (`pre_gpt.bin`, `pristine_*.img`): captured
  before any change, written back by `scripts/recovery/revert_to_factory.sh`.
- **Keys and decrypted firmware:** extracted from your own `config.img`
  (`scripts/populate-secrets.sh`) and decrypted with
  `scripts/firmware-ota/decrypt_firmware.py`.

See `repos.md` for the related repositories and your private folders.

## What this directory is NOT

- NOT the place to put new design docs. Design docs for the custom
  stack live in `../docs/`.
- NOT a duplicate of the design docs. If something is under
  `../docs/design/`, it stays there — this directory may link to it
  but should not re-explain it.
- NOT a dumping ground. Every file here has a listed purpose. If you
  add a file, add a row to the table above in the same commit.

## Rules

1. **Reference repos are read-only.** All `cp` operations copy FROM
   `ankermake-m5-*` INTO this directory. Never the other way around.
   See the user-level memory `reference-repos-readonly.md`.
2. **Private material stays out.** Keys, printer SNs, MQTT credentials,
   MAC addresses — NEVER checked into this directory. Provenance notes
   go in `keys-provenance.md` (which points at the real locations
   outside the project tree).
3. **If you supersede a copied doc**, add a line at the top of the
   copy noting when you superseded it and which file now holds the
   canonical version. Don't silently diverge.
