# Pristine firmware capture

Byte-perfect copies of the eMMC partitions the printer runs from, as captured
via the Ingenic X2000 USB download mode + patched SPL. All CRCs verified.

## Contents

| Path | Source (eMMC) | What it is |
|---|---|---|
| `spluboot_pre_gpt.bin` | LBA 0..2047 (1 MiB) | Anker's SPL + u-boot-proper (pre-GPT window; eMMC doesn't use JEDEC boot partitions) |
| `kernel2.img`          | LBA 149504..157695 (8 MiB) | u-boot legacy uImage, Linux-4.4.94 MIPS, load 0x80F00000 — the ACTIVE kernel |
| `rootfs2.img`          | LBA 165888..296959 (64 MiB) | squashfs v4.0 LZO — the ACTIVE rootfs (62 532 085 bytes squashfs + zero padding) |
| `rootfs2/`             | — | `unsquashfs`ed tree of `rootfs2.img`, 1389 entries including Anker's `maker_app` |
| `ota.img`              | LBA 296960..299007 (1 MiB) | Boot-slot pointer. First 12 bytes = `ota:kernel2\n`, rest zero. sha256 `<sha256-redacted>`. Flipping to `ota:kernel\n` boots the inactive slot. |
| `config.img`           | LBA 307200..323583 (8 MiB) | ESP-IDF NVS-style config: device keys (`upgrade.key` etc.), MQTT AES key, printer identifiers |

The printer runs from the kernel2/rootfs2 slot (per the `ota` partition
pointer); kernel/rootfs at LBA 2048/18432 are the INACTIVE slot (not captured
here — they are a safe write target for modified firmware).

## Capture provenance

Two SPL-based paths, same hardware (Ingenic X2000 USB download mode + our
patched SPL at `spl/spl_jzsdhci.c`):

- **`spluboot_pre_gpt.bin`** and earlier small partitions: `pyread.py` single
  CMD18 to DRAM, 8 MiB in ~23 s per power-cycle.
- **`kernel2.img` + `rootfs2.img`**: `pyread_dram.py` + `pyread_dram_chunk.py`,
  SPL stage=12 CMD18 → DRAM at 64 KiB per launch, stage=22 WDT re-enum between
  launches. 72 MiB captured across 14 power-cycles (~90 chunks/cycle). Combined
  file sha256 `<sha256-redacted>`.

CRCs on kernel2 verified byte-perfect (header <kernel-header-crc>, data <kernel-data-crc>).

## Privacy

`config.img` contains device-specific private material (the per-device
`upgrade.key`, MQTT AES key, printer SN/DUID/MAC, S/N-derived MQTT client-id).
Do not publish or send to external services. See project `keys/` directory
and §2/§7 of `FINDINGS.md`.
