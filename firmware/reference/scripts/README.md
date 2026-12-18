# reference/scripts — recovery, capture, and setup tooling

The scripts that get you back to a known-good reference state. Running
most of them requires the live printer wired up. They read device values
from environment variables (`secrets-env.md`), never from the code.

## Directory map

## Setup — do this ONCE before running anything else

1. Capture your printer's `config.img` + pristine partition snapshots per [`recovery/building-your-own-backup.md`](recovery/building-your-own-backup.md).
2. Run [`populate-secrets.sh`](populate-secrets.sh) — extracts RSA PEMs, plaintext identity, and computes sha256s into `~/.m5-env` + `~/.m5-secrets/`.
3. `source ~/.m5-env` in any shell that'll run recovery / flash / decrypt tooling.

All scripts below read `$M5_*` env vars; nothing is hardcoded to a specific printer. Full flow doc: [`secrets-env.md`](secrets-env.md).

## Directory map

| Subdir | Purpose | When to run |
|---|---|---|
| [`recovery/`](recovery/)         | Restore printer to pristine factory state | Something broke; need to get back to stock |
| [`capture/`](capture/)           | Make a new reference backup of the current printer | Before any invasive change |
| [`emmc-loader/`](emmc-loader/)   | USB-download-mode (SPL) eMMC read/write | Printer unbootable OR need to pull `config.img` for keys |
| [`firmware-ota/`](firmware-ota/) | Talk to Anker's cloud OTA + decrypt a bundle | Rebuilding a known-good plaintext firmware set |
| [`mqtt-setup/`](mqtt-setup/)     | Spin up a local Mosquitto broker + redirect printer to it | Phase-3 MQTT redirect (stock-firmware era) |
| [`analysis/`](analysis/)         | Protocol decoders + probes (no live hardware) | Decoding captured traffic or logs |

## `recovery/` — restore the printer to pristine state

Runs on your admin workstation. Needs `adb root` on the printer
(either rooted stock, or a working custom boot).

| File | Does |
|---|---|
| `building-your-own-backup.md`  | **Read this first on a new printer.** End-to-end guide to capturing your own recovery blobs: BOOT-pad soldering (1+2 not 1+3!), USB-download-mode entry, SPL deployment, partition captures, layout for your personal `m5-backup/`. |
| `revert_to_factory.sh`         | Reads `$M5_PRISTINE_OTA_PTR` from env; verifies sha256 against `$M5_PRISTINE_OTA_PTR_SHA`; `adb push`es the pristine pointer; flips the `ota` partition back to the pristine slot. Requires `~/.m5-env` to be sourced. |
| `README.md`                    | Walk-through: how to use the recovery toolkit. |
| `SHA256SUMS` (template)         | Template for integrity sums. The real sums are env vars set by `populate-secrets.sh` and checked at runtime; the template shows the format for anyone who wants a standalone file. |

**Where the bytes live:** `revert_to_factory.sh` writes back
`$M5_RESEARCH/unmodified-backup/{pre_gpt.bin, pristine_kernel2.img,
pristine_rootfs2.img, pristine_ota_pointer.bin}`: your own printer's blobs,
100+ MiB and tied to that one printer, so they are never in the repository.
Make them with `building-your-own-backup.md` **before** changing anything.
Without them a printer can still be used, but not put back byte for byte.

## `capture/` — make a new reference backup

| File | Does |
|---|---|
| `adb_full_backup.sh` | Via `adb shell dd`, pulls every mmcblk0 partition + pre-GPT + GPT backup to a timestamped folder. ~8 GB output. |

Use this before any invasive change (OTA, partition rewrite, SPL
flash). The output is your new personal recovery baseline.

## `emmc-loader/` — USB download mode (SPL + Python host)

This is the fallback path: printer can't boot Linux, but its ROM
accepts USB-boot via a BOOT-pad short at power-on. Scripts upload a
patched SPL to TCM/DRAM, run it, then read or write eMMC blocks over
USB bulk transfers.

| File | Does |
|---|---|
| `pyread.py`         | **Primary reader.** Read arbitrary LBA range to a file. Supports `--part config` / `--part ota` for the known partitions. |
| `pyread_chunk.py`   | Chunked reader + per-cycle re-enum (for reads > one DRAM window). |
| `pyread_tcm.py`     | TCM-sourced chunked reader (older path; kept for reference). |
| `pyread_dram.py`    | DRAM-window reader (64 KiB/launch; works but cycle-heavy). |
| `pyflash_chunk.py`, `pyread_dram_chunk.py` | Per-launch helpers run by `pyflash.py` and `pyread_dram.py`. |
| `pyflash.py`        | **Primary writer.** CMD25 multi-block writes from TCM; per-chunk WDT auto-reset. |
| `pydump.py`         | Single-block diagnostic reader; prints m[] + j[] mailbox words. Use when something's wrong. |
| `pyloop.sh`         | Auto-run harness: waits for USB re-enum, runs `pydump.py`. Good for SPL bring-up iteration. |
| `experimental/`     | Faster-but-unproven DRAM flasher and diagnostics; read its README first. |
| `patch66.py`        | **Current working SPL patch.** MSC0CDR=0xA020001D for init, 0xA0200001 for read. Apply to `~/tools/u-boot-2014.04/common/spl/spl_jzsdhci.c` + rebuild. |

**Build recipe** (requires `distrobox` with the `m5dev` container):

```bash
# Apply patch
python3 patch66.py ~/tools/u-boot-2014.04/common/spl/spl_jzsdhci.c
# Build
(cd ~/tools/u-boot-2014.04 && distrobox enter m5dev -- bash -lc \
  'CROSS_COMPILE=mipsel-linux-gnu- make -s spl/u-boot-spl.bin')
# Deploy
cp ~/tools/u-boot-2014.04/spl/u-boot-spl.bin ~/tools/ingenic-usbboot/spl.bin
```

## `firmware-ota/` — Anker OTA client + crypto

Pulls encrypted firmware bundles from Anker's cloud (for a given SN)
and decrypts them with the device's RSA private key.

| File | Does |
|---|---|
| `fetch_firmware.py`     | Talks to Anker's `/v3/hub/ota/get_rom_version` for a given SN + version, downloads the bundle, and saves the `secret_key_b64` metadata. |
| `fetch_ota_response.py` | Just the GET call; prints the full OTA response JSON (used when the response has `data=null`). |
| `decrypt_firmware.py`   | RSA-OAEP-SHA1 unwraps `secret_key_b64` using `upgrade.key`, then AES-256-CBC-decrypts the bundle with a zero IV. Writes the plaintext ZIP. |

**Needs:** `M5_UPGRADE_KEY`, set by `populate-secrets.sh`.

## `mqtt-setup/` — local broker + printer redirect

Phase-3 MQTT redirect: printer talks to your local Mosquitto, Anker's
cloud is cut off. Depends on the printer running Anker's stock
userspace (needs their MQTT client code). Not needed under the custom
firmware stack.

| File | Does |
|---|---|
| `Dockerfile`                   | eclipse-mosquitto wrapper (bind-mounted config/certs). |
| `docker-compose.yml`           | Spins up the broker with host-networking on ports 1883/8789. |
| `mosquitto/config/mosquitto.conf` | Broker config: anonymous-allowed on the LAN, TLS on the printer-facing listener. |
| `mosquitto/certs-example/`     | Placeholder dir for CA cert + server cert. |
| `gen-self-signed.sh`           | OpenSSL one-shot: make a self-signed CA + a server cert whose SAN matches the printer's `Domain` value. |
| `push-cert-to-printer.sh`      | `adb push`es the CA cert to `/usr/data/override/make-us.crt` and writes a bind-mount init script so the printer trusts our broker's chain. |
| `mqtt_payload_codec.py`        | Standalone encoder/decoder for Anker's MQTT payload format. `encrypt`/`decrypt` subcommands. Useful for traffic analysis without the full backend. |

**Order:**

1. `gen-self-signed.sh mycorp.local` — generate CA + server cert.
2. Drop CA + server cert into `mosquitto/certs/`.
3. `docker compose up -d` — broker running.
4. `push-cert-to-printer.sh certs/ca.crt` — install CA on printer.
5. Flip the printer's `nvs_app.MqttBroker` to point at your LAN IP.
6. Power-cycle; printer should start publishing on your broker.

## Backend setup scripts

`build_ota_bundle.py` and `push-domain-to-printer.sh` live in
`custom-firmware/backend/scripts/`. They serve stock-shape printers; the custom
firmware uses the Ed25519 bundle in `../../docs/ota/our-requirements.md`.

## `analysis/` — protocol decoders + probes

Pure-Python, no live-hardware requirement. Run against captured
traffic or logs.

| File | Does |
|---|---|
| `anker_crc_detect.py`      | Confirms CRC-16/XMODEM framing against known `@CMD*CRC\n` pairs. |
| `anker_mcode_probe.py`     | Safely probes custom M-codes over Anker's wrapped Marlin link. Has a built-in forbidden-setter list (e.g. `M3003 V` is a persistent nozzle-threshold write — avoid). |
| `decrypt_maker_app_log.py` | Decrypts `maker_app.log` + any libzzlog stream with the right key file. AES-128-CBC-PKCS5 per 80-byte record. |

## What you build or capture yourself

- **The SPL binary** (`u-boot-spl.bin`): build it from `emmc-loader/spl-source/`
  with `emmc-loader/patch66.py` (`../captures-manifest.md`, "SPL build").
  `patch66` is the working version; the earlier patches were intermediate
  steps and are not needed.
- **The pristine recovery blobs** (`pre_gpt.bin`, `pristine_*.img`): captured
  from your own printer into `$M5_RESEARCH/unmodified-backup/`
  (`recovery/building-your-own-backup.md`).
## Running them

`source ~/.m5-env` first, then run from here. Paths come from the env vars in
[`secrets-env.md`](secrets-env.md). `$M5_RESEARCH` (default `~/m5-research`)
is your own research folder (`../captures-manifest.md`).
