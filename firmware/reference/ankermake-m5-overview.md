# AnkerMake M5 — eMMC read + firmware key recovery

Right-to-repair work on the user's own M5 printer. Reads the on-board eMMC
via the Ingenic X2000 ROM USB download mode and recovers the firmware
signing keys.

## Status: DONE
- eMMC reader works: 8 MiB in ~23 s via CMD18 multi-block @ 6 MHz
- `config` partition pulled; three RSA-1024 private keys recovered
  (`upgrade.key` + two others next to `marlin.key`/`tmp.key` refs)
- OTA pipeline fully decrypted: RSA-OAEP-SHA1 unwrap of the server's
  `secret_key` → 32-byte AES key; AES-256-CBC with IV = 16 zero bytes
  decrypts the mislabeled `.zip` to a real ZIP. Extraction yields xImage,
  rootfs.squashfs, and Marlin/Boost/Nozzle STM32 firmwares. All md5s verify.
  See `loader/decrypt_firmware.py` and `FINDINGS.md` §5.

## Layout

```
spl/        patched U-Boot SPL source + built binary (u-boot-spl.bin, 8308 B)
            - spl_jzsdhci.c    : current working SPL (patch66 pattern)
            - spl_jzsdhci.c.bak*: iteration snapshots
            - soc.c            : board_init_r dispatches to spl_dump_emmc
            - u-boot-spl.bin   : deployed binary
loader/     host-side tooling (Python + shell)
            - pyread.py        : partition / LBA-range reader (primary)
            - pydump.py        : single-block diagnostic reader
            - pyloop.sh        : auto-run per USB re-enum
            - validate65.sh    : per-cycle init reliability check
            - patch*.py        : SPL-source patchers used during exploration
captures/   eMMC images read from the device
            - config.img       : 8 MiB — contains the keys
            - ota.img          : 1 MiB — "ota:kernel2\n" boot-slot marker
            - ota_*.img        : incremental test reads
            - block0.bin       : first-block MBR/GPT read
keys/       recovered PEM blocks (PRIVATE — do not publish)
logs/       console output from runs
```

## Where the live tooling still points

- `~/dtout/` is now a symlink to `captures/` — anything that writes to
  `$HOME/dtout/foo` lands here.
- `~/m5/*.py` and `~/m5/*.sh` are symlinks to `loader/` — pyread etc. still
  work under their old paths.
- `~/tools/ingenic-usbboot/spl.bin` is the live SPL (unchanged); it's a copy
  of `spl/u-boot-spl.bin`.
- `~/tools/u-boot-2014.04/` is the build tree (unchanged). The patched sources
  in `spl/` are copies — to rebuild, copy the file back:
  `cp spl/spl_jzsdhci.c ~/tools/u-boot-2014.04/common/spl/spl_jzsdhci.c`
  then `(cd ~/tools/u-boot-2014.04 && distrobox enter m5dev -- bash -lc 'CROSS_COMPILE=mipsel-linux-gnu- make -s spl/u-boot-spl.bin')`
  and `cp ~/tools/u-boot-2014.04/spl/u-boot-spl.bin ~/tools/ingenic-usbboot/spl.bin`.

## Use

1. Power-cycle printer with BOOT pads 1+2 shorted (USB download mode).
2. `distrobox enter m5dev -- python3 -u ~/m5/pyread.py --part config`
   - or `python3 -u ~/m5/pyread.py <start_lba> <nblocks> <outfile>`
3. One `PROGRAM_START1` per power-cycle (ROM constraint). Max ~128 MiB
   per launch (DRAM window).

## Technical notes

- SoC: Ingenic X2000 (MIPS XBurst II)
- eMMC: Samsung KLM8G1GETF (7.28 GiB, MID 0x15)
- Working init: MSC0CDR=0xA020001D (24 MHz EXCLK → 400 kHz) for init/CMD7
- Working read: bump MSC0CDR to 0xA0200001 (~6 MHz) after CMD7, then ONE
  CMD18 with AUTO_CMD12 + MULTI_BLK_SEL covering the full range
- CMD17 per-block has an unexplained hard wedge at 32 blocks (16 KiB page
  boundary); CMD18 at 6 MHz doesn't hit it
- `udelay()` works in download mode (CP0 counter runs); the earlier
  "udelay hangs" theory from memory was wrong — msc_reset / msc_check
  all function normally in the patch66 configuration
