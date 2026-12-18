# Captures manifest: the big artifacts you make yourself

None of the binary evidence behind this work is in the repository: eMMC
dumps, keys, Anker's firmware images and raw logs are tied to one printer,
are Anker's, or are both. This file lists what each artifact is and how to
produce it from **your own printer**. The scripts expect them in your own
research folder, `$M5_RESEARCH` (default `~/m5-research`), laid out as
below.

## eMMC captures (`$M5_RESEARCH/captures/`)

Made with the USB-download-mode reader (`scripts/emmc-loader/pyread.py`,
`scripts/recovery/building-your-own-backup.md`) or, once rooted, with
`scripts/capture/adb_full_backup.sh`.

| File | Size | What it is |
|---|---|---|
| `m5emmc.img`              | ~8 GB | Full eMMC dump (adb + `dd` after root) |
| `block0.bin`              | 512 B | First block (MBR/GPT), to confirm the GPT layout |
| `boot1_128k.bin`          | 128 KiB | eMMC boot partition 1: zeros (Anker doesn't use JEDEC boot) |
| `config.img`              | 8 MiB | `config` partition: holds the RSA private keys (`keys-provenance.md`) |
| `ota.img`                 | 1 MiB | `ota` partition: the `ota:kernel` / `ota:kernel2` boot-slot marker |
| `kernel2.img`, `rootfs2.img` | large | The inactive slot, for analysis and the rootfs rebuild |

## SPL region

| File | Size | What it is |
|---|---|---|
| `pre_gpt.bin` | 1 MiB | LBAs 0..2048: Anker's production SPL and u-boot. Read with `pyread.py 0 2048 pre_gpt.bin` |

## Firmware (`$M5_RESEARCH/encrypted_firmware/`, `$M5_RESEARCH/decrypted-firmware/`)

- Download the OTA package with `scripts/firmware-ota/fetch_firmware.py`.
- Decrypt it with `scripts/firmware-ota/decrypt_firmware.py`, using the
  key extracted from your own `config.img` (`scripts/populate-secrets.sh`).
  The result is xImage, rootfs.squashfs and the Marlin/Boost/Nozzle STM32
  images; check every MD5 against the package's `ota_update.in`.
- The Marlin decode (`marlin/re/`) reads the stock V3.1.25 image from
  `decrypted-firmware/zip-contents/upgrade_tmp/boost/v3.1.25/boost_firmware.bin`,
  or wherever `M5_STOCK_BIN` points.

## Live-system traces (after root)

`strace` of `maker_app_sample` against the Marlin UART, captured Marlin wire
traffic, and `maker_app.log` samples (decrypt with
`scripts/analysis/decrypt_maker_app_log.py`). These hold device identifiers:
keep them private. The clean, identifier-free Marlin captures used by the
tests are in `captures/marlin/`.

## Recovery artifacts (`$M5_RESEARCH/unmodified-backup/`)

Everything needed to put the printer back to stock, made before any change:
`pre_gpt.bin`, `pristine_kernel2.img`, `pristine_rootfs2.img`,
`pristine_ota_pointer.bin`. `scripts/recovery/revert_to_factory.sh` writes
them back; `scripts/populate-secrets.sh` records their sha256s in
`~/.m5-env`. Guide: `scripts/recovery/building-your-own-backup.md`.

## SPL build

The patched SPL is built from Ingenic's u-boot 2014.04 with
`scripts/emmc-loader/spl-source/` and `scripts/emmc-loader/patch66.py`
(build steps in `ankermake-m5-overview.md`). No binary is distributed.

## Keys (`~/.m5-secrets/`)

The PEM blocks extracted from your `config.img` by
`scripts/populate-secrets.sh`. **Private material**; see
`keys-provenance.md` for where they come from, without key content.

## When to put a capture in the repository

Only when it is small, free of identifiers and keys, not Anker's code, and a
committed script or test reads it (like `captures/marlin/`). Everything else
stays in `$M5_RESEARCH`.
