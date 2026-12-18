# Hardware notes

Measured or read on our board (`V811-X2000-V0.5`, 2022-05-30). Earlier these
existed only in private session notes.

## Parts

| Part | Detail |
|---|---|
| SoC | Ingenic X2000, 1.2 GHz, MIPS32r2 little-endian |
| RAM | 128 MiB LPDDR3 (`W63AH6NKB`) |
| eMMC | Samsung `KLM8G1GETF`, 7.28 GiB |
| Wi-Fi | Broadcom BCM43430 |
| Power-fail detect | GPIO `PA01` → `/dev/poweroff_detect_dev` (`poweroff_detect.ko`) |
| Chip ID | eFuse segment `CHIP_ID`; read with `cmd_efuse read CHIP_ID`. **Never `write`: eFuses are permanent** |

## Two different "128 MB"s

**RAM: 128 MiB, of which Linux gets 72 MiB.** The kernel command line has
`mem=100M rmem=28M`: 28 MiB is reserved for camera/video buffers, and the
kernel itself takes most of the rest of the difference (`MemTotal` 72,164 kB).
With Anker's app running, 47 MiB was still available.

**eMMC system slots: 2 × 64 MiB.** This is the split used for updates and
rollback. It is storage, not RAM.

| # | Name | Size | Use |
|---|---|---|---|
| p1 / p2 | kernel / rootfs | 8 / 64 MiB | system slot 1 |
| p3 / p4 | kernel2 / rootfs2 | 8 / 64 MiB | system slot 2 |
| p5 | ota | 1 MiB | which slot boots |
| p6 | backup | 4 MiB | |
| p7 | config | 8 MiB | ext4, `/usr/config`; survives updates |
| p8–p10 | reserve1–3 | 8 / 16 / 32 MiB | unused by Anker |
| p11 | userdata | 7,242 MiB | ext4, `/usr/data`; about 520 MiB used on stock |

`/usr/data` is mounted `sync`, so every write goes straight to flash. Batch
small writes.

## Power rails

Identical in normal boot and USB download mode, so a dead eMMC in download mode
is not a power problem.

| Pad | Voltage | Feeds |
|---|---|---|
| 5V | 5.11 V | input |
| 3V6 | 3.65 V | eMMC VCC |
| 1V8 | 1.81 V | eMMC VCCQ (eMMC I/O is 1.8 V) |
| 1V2 | 1.20 V | DDR |
| 0V9 | 0.94 V | SoC core |

The unlabelled pads down the right edge read 5.1 V in normal boot and 0 V in
download mode: that is a switched peripheral rail.

**Probe ground:** use the EMI shield can, a mounting hole, or the labelled GND
test pad. Motor-connector and UART ground gave offset readings.

## UART console

Left-edge `G/T/R/3V` header, 3.3 V, 3,000,000 baud 8N1 (`ttyS4`). Output only:
the printer ignores anything sent to it. Download mode prints about 2 bytes and
then nothing, which is a quick way to confirm you are in it.

## USB download mode, in practice

- Bridge BOOT lands **1+2**. 1+3 enumerates and then fails with `-32`.
- Power comes from the base cable; the top USB-C does not power the board and
  must be plugged in **before** power-on.
- Fully off first: fans stopped plus about 2 seconds.
- The device goes stale about 2 s after it appears, so start the script first
  and power on second.
- If chunked reads or writes stall around 85 launches, **try another USB port**.
  On a good port 4,362 launches ran in one go.
- udev rule for running without root, `/etc/udev/rules.d/70-ingenic-usbboot.rules`:
  `SUBSYSTEM=="usb", ATTR{idVendor}=="a108", ATTR{idProduct}=="eaef", MODE="0666"`
