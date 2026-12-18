# M5 right-to-repair findings log

Running record of everything we've learned. Session dates in brackets.

## 1. eMMC read pipeline [2026-12-05] ✅
See `README.md` for layout. The working path is:
1. Patched U-Boot SPL (patch66 pattern) inits the Samsung eMMC via CMD0/CMD1/CMD2/CMD3/CMD7 at 400 kHz using `MSC0CDR=0xA020001D`
2. After CMD7 selects the card, bump MSC0CDR to `0xA0200001` (~6 MHz)
3. Hand-roll ONE CMD18 multi-block read for the full requested range with
   `MSC_AUTO_CMD12_ENABLE | MSC_MULTI_BLK_SEL_BIT`
4. Drain DRAM over USB in 256 KiB sub-transfers
Throughput: **~2.8 MiB/s** (8 MiB in 23 s)
Hard constraint: **one SPL launch per power-cycle**, DRAM window ≤ 128 MiB.
Dead end: CMD17 per-block hangs at 32 blocks (eMMC page boundary); no reset
strategy clears it. CMD18 at 6 MHz sidesteps the problem entirely.

## 2. Keys recovered from `config` partition [2026-12-05] ✅
Layout at offset 0x04c820–0x04c860 in `config.img` is an ESP-IDF-style NVS key
directory with filename entries: `upgrade.pub`, `upgrade.key`, `marlin.key`,
`tmp.key`. The actual PEM blobs live at:

| PEM offset | Type | Purpose (inferred) | n (first bytes)    |
|---|---|---|---|
| 0x180400 | RSA-1024 PRIVATE | `marlin.key` or `tmp.key` | `<modulus-prefix-redacted>` |
| 0x180800 | RSA-1024 PRIVATE | the other one             | `<modulus-prefix-redacted>` |
| 0x680400 | RSA-1024 PUBLIC  | `upgrade.pub`             | `<modulus-prefix-redacted>` |
| 0x680800 | RSA-1024 PRIVATE | **`upgrade.key`** (modulus matches 0x680400) | `<modulus-prefix-redacted>` |

All saved to `keys/` and verified with `openssl rsa -check` (all pass).

Also found in `config.img` (**private — never publish**):
- `AesKey=<REDACTED_AES_KEY>` —
  the per-device MQTT channel AES key (same as `mqtt_key` in ankerctl config)
- `MqttPwd=<PRINTER_MAC_HEX>` — the printer's wifi MAC
- `MqttClientId=dev_fdm_<REDACTED_check_code>_<PRINTER_SN>`
  (the check_code portion = MD5(sn+last4+mac) = the ankerctl v1 "check_code";
  confirms the client-id derivation)
- `Domain`, `MqttBroker`, assorted article URLs

## 3. Firmware OTA fetch [2026-12-05] ✅
`loader/fetch_firmware.py` calls Anker's `/v2/hub/ota/get_rom_version` with
the printer's SN + sec-code (via the existing `libflagship/seccode.py`) and
downloads the current firmware package.

Current firmware version returned for our V8111: **`V3.3.20_3.2.2`**
- File: `ANKER_5X_V3.3.20_3.2.2_202412052039.zip`  (58 628 144 B,
  md5 `013e4d94dca1e3c92ef9fe2b7d81f254`, sha256
  `<sha256-redacted>`)
- Saved to `encrypted_firmware/` as instructed
- Named `.zip` but is NOT a zip (`file` says `data`); first bytes
  `5917 459b b6e7 8d56 b4a8 1e0b bc96 8e1f` — high entropy, clearly encrypted
- The OTA response also carries a `secret_key` field: a base64 blob of
  128 bytes (= one RSA-1024 ciphertext)

CLI note: `ankerctl http calc-sec-code` is documented as taking `DUID MAC`
but `seccode.py` requires the hex SN (`AK7…`) as the first arg, not the
alphabetic DUID (`USPRAKM-…`). Passing the DUID raises `ValueError: invalid
literal for int() with base 16: 'M'` in `gen_base_code`.

## 4. RSA key for OTA secret_key wrapping [2026-12-05] ✅
Decrypting the base64 `secret_key` with each recovered private key, **using
RSA-OAEP with SHA-1 MGF1**, succeeds *only* with `03_rsa_private_key_at_0x680800.pem`
(which is the matching private for `upgrade.pub` at 0x680400). The decrypted
payload is **64 bytes of ASCII hex characters**, ie the server sends a
32-byte key encoded as a 64-character hex string:

```
<sha256-redacted>
```

PKCS#1 v1.5 "decryption" also succeeds with keys 00, 01, and 03 but produces
different-length junk — these are false positives from v1.5 unpadding.
OAEP-SHA256 fails cleanly. **The encryption is RSA-OAEP-SHA1 with the
device-specific `upgrade.key` as the private half.**

## 5. Firmware AES decryption [2026-12-06] ✅
**Scheme:** `AES-256-CBC` with **IV = 16 zero bytes**, key = the raw 32-byte
plaintext of `secret_key` (post RSA-OAEP-SHA1).

The month-long wall was a one-character typo in the recorded key — this
session re-ran `fetch_ota_response.py`, re-decrypted the fresh `secret_key`
blob, byte-compared, and found pos 42 differed (`e` vs `a`). The real key is:
```
<sha256-redacted>
```
(the recorded key had one wrong hex digit).

With that one character fixed, AES-256-CBC zero-IV decrypts to a valid ZIP.
Block 0 (bytes 0–15) is garbled because the real IV wasn't zero — however,
`zipfile` locates entries via the End-of-Central-Directory record at the
end of the file, not the first LFH, so the garbled 16 bytes are harmless.
The only entry that would need bytes 0–15 is the `upgrade_tmp/` directory
header, which is a zero-byte entry anyway.

### Contents (91 entries, all md5s verified against `ota_update.in`):
| Image | Size | Notes |
|---|---|---|
| `upgrade_tmp/x2100/v3.3.20/xImage` | 3 911 744 B | u-boot uImage, Linux 4.4.94 MIPS, load 0x80F00000 |
| `upgrade_tmp/x2100/v3.3.20/rootfs.squashfs` | 62 533 632 B | SquashFS v4.0 LZO, 1389 inodes, 128 KiB blocks |
| `upgrade_tmp/marlin/v3.2.2/marlin_firmware.bin` | 482 596 B | STM32 Cortex-M image (SP=0x200051b0, reset=0x0800c2e4) |
| `upgrade_tmp/boost/v3.1.25/boost_firmware.bin` | 388 392 B | STM32 Cortex-M image |
| `upgrade_tmp/nozzle/v1.0.43/nozzle_firmware.bin` | 38 744 B | STM32 Cortex-M image |
| `ota_update.sig` (×4) | 256 B | RSA-1024 PKCS#1 signature per component |

### How the OTA pipeline works end-to-end
1. Client calls `/v2/hub/ota/get_rom_version` with SN + sec_code + sec_ts
2. Server returns `full_package.file_path` (S3 URL) and a `secret_key`
   (base64 of a 128-byte blob = one RSA-1024 ciphertext, **freshly wrapped
   per request** — the padding randomness in OAEP means the same key wraps
   to a different ciphertext every call)
3. Client downloads the file from S3 — it's an AES-256-CBC blob mislabeled
   as `.zip`
4. Client decrypts `secret_key` via **RSA-OAEP-SHA1** with the device's
   `upgrade.key` (the matching private for `upgrade.pub`, stored in the
   `config` partition and recovered in §2)
5. The RSA-decrypted payload is a 64-character ASCII hex string (64 bytes),
   `unhex()`'d to 32 raw bytes = the AES key
6. Decrypt the blob with AES-256-CBC, zero IV; the result is a plain ZIP
7. Extract and verify per-component md5s from `ota_update.in`

### Notes on `3DPrintAnkerMake` IV
Anker uses `b"3DPrintAnkerMake"` as the hardcoded IV for MQTT-channel
AES-CBC (`libflagship/megajank.py:25-30`) and likely for login-cache AES.
It is **not** used for firmware blobs. Firmware CBC IV is just all zeros.

### Rootfs2 eMMC read not needed
We never actually needed to read rootfs2 — the OTA bundle itself contains
the rootfs.squashfs and marlin firmware (both in encrypted form, and we
now have both plaintexts). The failed 64 MiB CMD18 read (SPL wedged past
50 min) has been shelved; not worth another power-cycle.

## 6. What it takes to upload modified firmware [2026-12-06]

### Signature scheme (gate we have to clear)
`ota_update.sig` is an **RSA-2048 PKCS#1 v1.5 SHA-256** signature over the
`ota_update.in` file. Verified on-device with `/usr/bin/fw_pub_key.pem`
(2048-bit RSA public key from the rootfs). **We do not have the matching
2048-bit private key** — it stays on Anker's build servers.

A per-chunk `md5` list (`ota_md5_<name>.<md5>`) is also checked but is
not cryptographic; recomputing it after any change is trivial.

The hex-string AES key that wraps the ZIP is per-OTA, served through
the API, and is already fully understood (§5). It's not an obstacle.

### Where each check lives
1. **`/usr/bin/upgrade_app`** (MIPS ELF, dynamically linked, stripped):
   downloads the encrypted bundle, `zz_security_aes256_decrypt` -> unzip into
   `/usr/data/upgrade_tmp/`, then for each component
   (x2000 / marlin / nozzle / boost / mtbox / button / calibr) calls
   `RSA_verify(ota_update.in, ota_update.sig, fw_pub_key.pem, SHA256)`.
   On failure: `"<component> firmware verify failed"` and abort.
2. **`/etc/ota_bin/local_ota_update.sh`** then just validates per-chunk md5
   and writes to the inactive eMMC partition. No crypto. `upgrade_app`
   calls it via `system()`.
3. **`/etc/ota_bin/mmc/ota_local_method.sh`** picks the destination slot
   from `mmc_read_str ota` (contents of the `ota` eMMC partition — the
   same 1 MiB partition we already read as `ota:kernel2\n`) and flips it
   at the end with `mmc_write_str ota ota:<name>`.
4. **u-boot -> xImage**: no crypto. uImage header is CRC32 only (<kernel-header-crc>
   header, <kernel-data-crc> data). Recomputable from scratch.

### Realistic routes to run modified firmware
1. **SPL eMMC WRITE (hardware route — recommended).** Add a write
   counterpart to the existing SPL reader (CMD24/CMD25 with the same
   6 MHz clock and MULTI_BLK_SEL). Write a modified `rootfs.squashfs`
   straight into the inactive `rootfs`/`rootfs2` partition (both are
   128 MiB on eMMC), then overwrite the 1 MiB `ota` partition's text
   contents (`ota:kernel` or `ota:kernel2`) to point at the slot we just
   wrote. No signature check fires because `upgrade_app` never runs.
   The u-boot CRC on xImage is easy to recompute. One-time cost: port
   SPL write code. Repeatable for every change.
2. **Patch once, OTA forever.** Use route 1 one time to install a rootfs
   where either (a) `upgrade_app` has its `RSA_verify` call NOPed or
   always-returns-OK or (b) `fw_pub_key.pem` is replaced with the
   public half of a key we control. After that, run a private OTA
   server on the LAN (edit `/etc/ota_info`'s `ota_site=` line) and
   push anything signed with our own private key.
3. **u-boot UART console** (if open). Serial pads are already identified
   from the USB-boot work; a `printenv`/`bootm` prompt would let us
   boot an initramfs we supply, with no signature check. Not yet probed.

### Things that would help but aren't blockers
- `adbd` is present in the rootfs with debug_info (not stripped) but
  `init.d/S90usb` only starts USB-ADB when `maker_app_sample` or
  `factory_test_5x` is running — i.e. factory/dev mode. In the shipped
  image ADB is not exposed.
- `efuse_read` / `upgrade_cpuid_get` / `CHIP_ID` are referenced but the
  AES key for the OTA bundle itself is per-session from the server
  (confirmed by successful decrypt), not CPU-bound.
- `/usr/config/upgrade/marlin.key` (= `00_rsa_private_key_at_0x180400.pem`
  or `01_...0x180800.pem` — the RSA-1024 keys from the config partition)
  is used over UART toward the Marlin MCU, not for ZIP verification.

### First concrete step (when the user wants to pursue this)
Author the SPL write path: mirror the working read in `spl_jzsdhci.c`
but with CMD24 (single block) first for proof-of-concept against the
`ota` partition (1 MiB, easy to brick-recover since it's a tiny text
file), then CMD25 with AUTO_CMD12 + MULTI_BLK_SEL for the large writes.
Validate by writing `ota:kernel\n` or `ota:kernel2\n` and watching the
boot slot flip. From there, writing a modified rootfs is the same code
at a different LBA.

### 6a. SPL CMD25 write path works (TCM-sourced) [2026-12-06] ✅
Extended `spl_jzsdhci.c` with a new `stage==13` dispatch. Gated on
arm-magic `0xA54E4B52` at `0xb240142c` to prevent accidental writes.
Pipeline:
1. Host uploads SPL to TCM at `0xb2401000`
2. Host uploads payload (<= ~16 KiB) to TCM at `0xb2404000` (above SPL,
   below the end of the ROM-reachable SRAM window)
3. Host sets `0xb2401418=0xb2404000` (SPL source addr), `0xb2401420=13`
   (stage), `0xb2401424`=start_lba, `0xb2401428`=nblocks,
   `0xb240142c=0xA54E4B52` (arm)
4. Host issues `VR_PROGRAM_START1` once per power-cycle (ROM rule
   unchanged)
5. SPL does CMD0/1/2/3/7 + 6 MHz clock bump + ONE CMD25 with
   `MSC_AUTO_CMD12_ENABLE | MSC_MULTI_BLK_SEL_BIT` + `~MSC_DATA_XFER_DIR_BIT`
   (direction = write)
6. For each block: wait `MSC_BUF_WR_READY_STAT_BIT`, write 128 u32 from
   TCM into `MSC_BUF_DATA_R`, clear the status bit
7. Wait `MSC_XFER_COMPLETE_STAT_BIT`, reset CMD+DAT state

Markers: `m[0]=0x5B000000|nob` while writing (0x5A is reader), `m[3]`=blocks
put, `m[4]=0x5B040001` on full success. Reader `0x5A040001` unchanged.

**Verified end-to-end:** wrote a 512 B ASCII banner to LBA 372736
(start of `reserve3`), md5 matches on re-read across power cycles.

### 6b. DRAM write path: works end-to-end but DRAM uploads are corrupt [2026-12-06]

**What works:**
- Multi-launch per power-cycle is OK — the "ONE PROGRAM_START1 per
  power-cycle" from earlier memory was wrong (it came from pyread's 2s
  sleep that always waits past SPL completion before probing). Verified
  with `loader/test_relaunch.py`.
- Two-launch flow: L1 = SPL stage=1 (sdram_init + CPM ungate + early
  return), host uploads to DRAM, L2 = SPL stage=13 writes DRAM to eMMC.
  L2 completes cleanly with `m[4]=0x5B040001` and `put=128/128`.
- L1 MUST be stage=1. Using stage=12 for L1 leaves eMMC/MSC in a state
  that wedges L2's CMD25 (SPL doesn't return for 300+s).
- `soc.c` now has a skip-`sdram_init` gate: set `0xb2401414 = 0xDEADF00D`
  before launching a second SPL in the same cycle; `board_init_f` skips
  `sdram_init()` so the host's DRAM payload isn't re-trained away.
  Self-clearing after read. Don't re-upload the SPL between launches —
  the SPL binary spans the control-word addresses (0xb2401414 is inside
  the load window) and re-uploading clobbers the flag.

**What's broken:**
- DRAM uploads via the Ingenic ROM get corrupted in some device states.
  Pattern: every 32-bit word has its upper 16 bits zeroed, and even
  the surviving half is byte-scrambled (readback byte N contains an
  input byte from a different position). Not pattern-dependent; same
  upload at the same address gives the same mangle.
- The CMD25 write itself is honest: it streams whatever's in DRAM to
  eMMC. The readback across a power-cycle shows the exact corruption
  pattern the host saw in DRAM post-upload — so the corruption is in
  the ROM's USB-to-DRAM path, not CMD25.
- Repro is state-dependent: in a fresh USB state uploads succeed
  bit-for-bit (2 KiB / 4 KiB / 8 KiB / 32×2 KiB all match). After an
  SPL launch the behavior changes, but inconsistently — in one session
  `test_relaunch.py` did L1 stage=1 then uploaded 4 KiB cleanly; in
  this session the equivalent sequence corrupts. Also: after some L1
  returns, a single read via `read_mem` wedges the ROM USB mediator.

**Diagnosis as of 2026-12-06 evening:** corruption pattern is `output[4k]
= input[4k+4]`, `output[4k+1] = input[4k+1]`, `output[4k+2..4k+3] = 0`.
Upper 16 bits of every u32 always zero. Not fixed by `VR_FLUSH_CACHES`,
`usb.reset`, cached-vs-uncached KSEG0/KSEG1 addresses, or chunking size
(16 B through 8 KiB all corrupt identically). The eMMC write itself is
honest — it streams whatever is in DRAM.

Strongly consistent with our `sdram_init()` configuring the DDR
controller for a 16-bit data path when the X2000 needs 32-bit. The
Ingenic ROM's USB-to-DRAM DMA engine writes 32 bits per word, only the
low 16 bits land in DRAM, the upper 16 bits get dropped, and the FIFO
alignment shifts by two bytes per word — exactly the pattern we see.

**Likely fix path:** replace our `sdram_init()` with the one from the
Ingenic reference stage1 (`~/tools/ingenic-usbboot/spl.bin.orig`,
10360 B — proven to support DRAM stage2 uploads with their official
`usbboot` tool). Either (a) use the reference SPL as L1 and jump to
our custom write path from there, or (b) diff our DDR init against
theirs and port their width/bank/delay settings into our tree.

Secondary data point for next session: our TCM uploads (at 0xb2404000)
always work, so the ROM's TCM path is fine; the bug is DDR-specific.
Our L1 stage=1 does `sdram_init` AND leaves DDR alive for L2 — DDR
reads work (SPL reads from DRAM@0xa0100000 = corrupted data = what the
host put there), but DDR WRITES from the ROM DMA fail to fill the full
32-bit word. Repro steps once a fresh session is set up:
1. power-cycle into USB download mode
2. `python3 ~/m5/pywrite.py 372800 128 write-test/marker_dram_64k.bin`
3. observe `put=128/128`, then read-back shows the scramble pattern

### Earlier dead-end: in-SPL handshake
First DRAM attempt had SPL spin on a GO-magic word after `sdram_init`.
That starved the ROM's USB mediator and wedged the device: the mediator
is NOT serviced during `PROGRAM_START1` execution. Discarded once we
confirmed multi-launch works — SPL cannot wait for host-supplied data
mid-launch. CMD1-style pacing (short bounded inner spins + register
reads) did not help either; the mediator is simply off.

## 6c. SPL WDT auto-reset + TCM-chunk flasher [2026-12-06] ✅ (small writes)
`loader/pyflash.py` + `pyflash_chunk.py` + SPL write path with auto-reset:

- Host leaves BOOT pads 1+2 permanently bridged. Every WDT-triggered reset
  re-enters USB download mode → USB re-enumerates at a new address.
- SPL `stage=13` write path ends with WDT reset ONLY if full chunk wrote
  successfully (`_put == _bpc && !_derr`), gated on
  `0xb240141c == 0x0DEAD0DE`. Uses WDT regs at `0xb0002000`:
  `TCU_TSCR=(1<<16); TCSR=(1<<1)|(3<<3); TCNT=0; TDR=10; TCER=1; spin;`
- pyflash forks a fresh Python child per chunk (avoids libusb's stale
  device-list after re-enum). Polls `/sys/bus/usb/devices/*/{idVendor,
  idProduct,busnum,devnum}` to detect the new address — reliable where
  libusb's `find` is cached.
- State file `<infile>.flash_state_lba<lba>.json` next to the input;
  resume-safe. See `RESUME.md`.

**Verified end-to-end:** 256 KiB write to `reserve3`, 16 chunks across 3
power-cycles. ~7-8 writes per power-cycle before something (eMMC write
cache? wear-level state? MSC/MMC combo?) wedges. After that the current
chunk partially writes (~4/32 blocks), SPL reports failure, WDT does not
fire, and the next launch hits a card that can't return to TRAN.

**Scaling limit:** for a 60 MiB rootfs = 3840 chunks / 7 per cycle ≈ 550
power-cycles. Not viable for the user's "no manual resets" constraint.
Good for small writes only (flip `ota` boot-pointer = 1 chunk; patch a
small region of a rootfs if you know exactly which bytes).

**Also, after our many retry-writes in debugging, reads from the write
area now hang the SPL for the full 300 s budget — the card's internal
state for that LBA range is scrambled. Reads at LBA 0 still work.**

## 6d. Option A port plan: DDR init from Anker's production SPL [2026-12-06]
Started. The DRAM-upload corruption (§6b) is the real blocker for a
single-launch MiB-scale flash. Fix: replace our halley5-reference DDR
parameters with whatever Anker's production SPL uses for the actual DRAM
chip on the M5.

**Built but not yet validated:**
- SPL `stage=20`/`stage=21`: eMMC CMD6 (R1b) switches PARTITION_CONFIG to
  boot1/boot2, waits for DAT inhibit clear + CMD13 TRAN, then the existing
  CMD18 read path streams the boot partition into DRAM. Markers:
  `m[2] = 0x5CC60000 | es<<8 | ns` (CMD6 complete status),
  `m[1] = 0x5CC60001/0` (CMD13 TRAN ok/timeout), `j[1]` = last R1,
  `j[2]` = retry count.
- `loader/pyread_boot.py <1|2> <nblocks> <out>` host runner.
- `loader/ddr_extract.py` — scans a binary for known DDR register
  addresses (`0xb34f0000 DDRC`, `0xb3012000 DDRC_APB`) and known halley5
  values. Validated on our own SPL (finds our halley5 table at
  offset 10 440).

**Next step (needs one power-cycle):** run `pyread_boot.py 1 256 ...` to
pull 128 KiB of boot1. If SPL present there, `ddr_extract.py` on it shows
which regs are set with which values. Deltas vs halley5 get edited into
`arch/mips/include/asm/arch-x2000/ddr_reg_values.h`. Rebuild SPL. Test
DRAM upload with `loader/test_relaunch_dram.py`.

## 6e. Chunked TCM reader + Anker's SPL captured [2026-12-07]
The boot-partition path from §6d didn't pay off: `pyread_boot.py 1 256`
returned 128 KiB of zeros (card CMD6/TRAN markers all correct, data
genuinely empty). The M5's eMMC doesn't use JEDEC boot partitions —
SPL + u-boot proper live in the user-area pre-GPT window (LBA 34-2047,
~1 MiB; first GPT partition `kernel` starts at LBA 2048).

**Chunked TCM reader built** — mirrors §6c's chunked flasher:
- SPL additions (`spl_jzsdhci.c`):
  - `stage=14`: CMD18 read, destination overridden to TCM `0xb2404000`,
    cap 32 blocks (16 KiB).
  - `stage=22`: WDT register dance + `while(1);`. Zero card init. Used
    between read chunks to re-enter download mode.
- Host:
  - `loader/pyread_chunk.py <lba> <nblk> <outfile> <file_offset>` — one
    chunk. Uploads SPL, launches stage=14, polls for SPL return (timeout
    pattern from pyread.py: ROM USB mediator is dormant while SPL runs,
    comes back on return), drains TCM into outfile, writes CTL[stage=22]
    and PROGRAM_START1 to fire WDT.
  - `loader/pyread_tcm.py <start_lba> <nblocks> <out>` — orchestrator.
    Forks per-chunk child, watches sysfs for re-enum, resumes from state
    file.

**Verified unattended end-to-end:** 1 MiB (2048 blocks, LBA 0-2047) read
in **152.8 s** (~6.7 KiB/s) with no manual intervention after one
power-cycle. 64 WDT reset/re-enum cycles. sha256 of capture:
`<sha256-redacted>`.

**Anker's production SPL confirmed in the capture:**
- `LPSM` Ingenic SPL magic at file offset `0x4400` (LBA 34).
- `U-Boot SPL 2013.07 (Aug 05 2022 - 21:33:58)` at offset `0x81fd`.
- `console=ttyS4,3000000n8` bootargs at offset `0x8144`.

**DDR init — §6d resolved, no port needed:**
`ddr_extract.py` on the capture found THREE DDR parameter tables Anker's
SPL carries (at offsets 34984, 35168, 35352 — each 184 B). The middle
one, Table B @ 35168, matches our `halley5` reference VALUES EXACTLY:
DDRC_CTRL=0x0000b092, MMAP0=0x000020f8, MMAP1=0x00002800,
REFCNT=0x40b60083, TIMING1-5 all identical, MR0-3, MR10/11/63 identical,
CFG byte 0x82 vs halley5's 0x2a in upper byte but core field (0x2a29)
matches. CGUC0=0x11111111, MEMCFG=0x12 — all identical. Tables A and C
are alternate chip variants Anker's SPL selects between at probe time.

**Conclusion:** our DDR init was never wrong. The M5 uses Table B's
chip (plausibly `NK6CL256M16DKX-H`-style — chip ID string at offset
35304 in the capture). The DRAM-upload corruption described in §6b is
an artifact of the ROM's USB-DMA upload path, not DDR controller
programming. Not worth fixing further right now — chunked TCM read and
write give unattended access to any eMMC region at ~6-7 KiB/s. A 60 MiB
rootfs writes in ~2.5 h unattended with BOOT pads bridged.

**Active boot slot:** `ota` partition content is `ota:kernel2\n` — the
printer runs kernel2/rootfs2 (LBA 149504 / 165888, slots 2). The
inactive slots kernel/rootfs at LBA 2048 / 18432 are the safe write
targets for modifying firmware.

## 6f. 72 MiB active-slot pull: kernel2 + rootfs2 captured [2026-12-07] ✅
Built DRAM-backed chunked reader to replace §6e's slow 6.7 KiB/s TCM path.
- `loader/pyread_dram_chunk.py` — one SPL stage=12 launch (CMD18 → DRAM at
  `0xa0000000`), drains DRAM, fires stage=22 WDT. Two-phase STATUS poll
  (wait for `RUNNING`, then wait for not-`RUNNING`) matches soc.c's actual
  status writes; earlier single-poll race broke detection on fast launches.
- `loader/pyread_dram.py` — orchestrator, 128 blocks (64 KiB) per launch.

**Chunk-size threshold (sweep):** stage=12 DRAM at 128 blocks completes in
~0.4 s SPL + ~0.03 s drain; at 512 blocks the SPL hangs permanently (WDT
can't recover — needs a true power-cycle). Sharp wall between the two; we
did not narrow further. 64 KiB is plenty.

**Per-cycle ceiling:** after ~83–91 chunks (~5–6 MiB) the ROM USB mediator
wedges past WDT recovery and the printer needs a true power-cycle. Captured
state file (`<outfile>.read_state.json`) resumes seamlessly from the next
cycle. For 72 MiB expect ~14 cycles.

**Captured, verified, split:**
- `captures/kernel2.img` (8 MiB) — LBA 149504..157695. uImage header CRC
  <kernel-header-crc> ✓, data CRC <kernel-data-crc> ✓ (byte-perfect across 14 cycles).
  Linux-4.4.94 MIPS, load 0x80F00000, built 2024-12-05 by Anker.
- `captures/rootfs2.img` (64 MiB) — LBA 165888..296959. Squashfs v4.0 LZO,
  62 532 085 bytes + zero padding. 1389 inodes. `unsquashfs` mounts cleanly.
- Combined `kernel2rootfs2_72M.bin` deleted (redundant with the split pair).

**Extracted rootfs tree:** `firmware/pristine/rootfs2/` (151 MiB on disk),
contains Anker's `maker_app` init (`etc/init.d/S99maker_app_shell`), full
busybox userspace, libs including `/usr/lib/lib3Dprint.so` (4 MiB — the
3D-print pipeline). ADB binary present but gated on factory test modes.

## 7. Pre-us-modified state (pristine artifacts captured)
Everything below is byte-identical to what Anker shipped on this printer.
Nothing has been written back to the eMMC. Kept as the baseline for diffs
and brick recovery.

- **`firmware/pristine/README.md`** — layout + provenance summary.
- **`firmware/pristine/spluboot_pre_gpt.bin`** (1 MiB, pre-GPT window
  LBA 0..2047) — Anker's SPL + u-boot proper. Contains:
  - `LPSM` Ingenic SPL magic @ 0x4400 (LBA 34).
  - `U-Boot SPL 2013.07 (Aug 05 2022 - 21:33:58)` @ 0x81fd.
  - Three DDR parameter tables @ offsets 34984/35168/35352. Table B is
    the one this printer's DDR chip uses — matches our halley5 reference.
  - `console=ttyS4,3000000n8` bootargs @ 0x8144.
- **`firmware/pristine/kernel2.img`** (8 MiB, active kernel slot,
  LBA 149504..157695) — uImage, Linux-4.4.94 MIPS, load 0x80F00000.
  CRCs verified.
- **`firmware/pristine/rootfs2.img`** (64 MiB, active rootfs slot,
  LBA 165888..296959) — squashfs v4.0 LZO, 1389 inodes.
- **`firmware/pristine/rootfs2/`** — `unsquashfs` of the above. The
  `maker_app` and 3D-print pipeline live under `usr/lib/` and are started
  by `etc/init.d/S99maker_app_shell`.
- **`firmware/pristine/ota.img`** (1 MiB, LBA 296960..299007) — boot-slot
  pointer. Entire content is 12 bytes `ota:kernel2\n` followed by zeros.
  sha256 `<sha256-redacted>`.
  Captured 2026-12-07 and byte-identical to the Dec-5 capture — pointer is
  stable. Flipping to `ota:kernel\n` boots the inactive slot.
- **`firmware/pristine/config.img`** (8 MiB, LBA 307200..323583, symlink
  to `captures/config.img`) — ESP-IDF NVS. Contains `upgrade.key` (RSA-1024
  private half of the OTA key pair), `marlin.key`, MQTT AES key, printer
  identifiers. **Private — see §7 of the private-ids section below.**
- **`captures/`** — raw dumps and intermediate pulls (ota probes, boot
  sector, config). `firmware/pristine/` is the curated view of these.
- **`keys/`** — the four RSA PEMs recovered from `config.img` (3 private
  + 1 public). All verified with `openssl rsa -check`.
- **`encrypted_firmware/ANKER_5X_V3.3.20_3.2.2_202412052039.zip`** — the
  current OTA bundle as downloaded from Anker's server (NOT a zip — AES-256
  ciphertext). md5 `013e4d94dca1e3c92ef9fe2b7d81f254`.
- **`decrypted-firmware/`** — same bundle after AES-256-CBC decrypt with
  IV=0 and the 32-byte key the server sent (base64 `secret_key`, unwrapped
  with RSA-OAEP-SHA1 using `upgrade.key`).

## 8. Post-us-modified state (completed & workable)
End-to-end capabilities built on top of the pristine state. Each item has
been verified and is reusable for ongoing modification work.

- **SPL-based eMMC read, any region, any size, unattended**
  - `loader/pyread.py` — single CMD18 to DRAM, up to 128 MiB per power-cycle,
    ~2.8 MiB/s. Best for 1–8 MiB pulls when you can power-cycle between
    them.
  - `loader/pyread_tcm.py` + `pyread_chunk.py` — stage=14/22 TCM chunks with
    WDT re-enum. Any size, unattended at 6.7 KiB/s (~1 MiB per 150 s with
    BOOT pads bridged). No power-cycle between chunks.
  - `loader/pyread_dram.py` + `pyread_dram_chunk.py` — stage=12 DRAM chunks
    at 64 KiB/launch with WDT re-enum. Any size, unattended at ~85 KiB/s
    (~5 MiB per cycle, ~90 chunks). 1152 launches = 72 MiB verified byte-
    perfect across 14 cycles.
- **SPL-based eMMC write (small payloads)** — `spl_jzsdhci.c` stage=13
  (TCM-sourced CMD25), gated on arm-magic `0xA54E4B52` at `0xb240142c`.
  Writes verified across power-cycles. `pyflash.py` chunks + WDT re-enum
  for unattended flashing (≤ ~16 KiB per chunk). 60 MiB rootfs writes in
  ~2.5 h unattended. DRAM-sourced write path remains broken (§6b).
- **SPL stage=22 WDT-only re-enter** — bare WDT register dance + spin.
  Used between chunks to re-enter download mode without a manual reset.
- **OTA fetch pipeline** — `loader/fetch_firmware.py`, signed with
  `ankerctl`'s `seccode.py`. Returns the current version + `secret_key`
  for this printer.
- **OTA decryption** — RSA-OAEP-SHA1 unwrap of server `secret_key` using
  this printer's `upgrade.key`, then AES-256-CBC decrypt with IV=0.
  Scripted to produce a fresh plaintext bundle from any fetch.
- **Private-key recovery** — four PEMs extracted from `config.img`
  (`upgrade.key`, `upgrade.pub`, `marlin.key`, `tmp.key`). Saved in `keys/`.
- **`upgrade_app` RSA-verify bypass patch** — 12-byte patch to
  `/usr/bin/upgrade_app` at VMA `0x0040d794` turns `update_cfg_file_verify`
  into an unconditional `return 1`. One patch neutralizes signature checks
  on all 8 signed components (x2000 / marlin / nozzle / mtbox / button /
  calibrate / boost / update); verified by analyzing all 9 call sites, which
  all compare return against 1 (directly or via first-call's result cached
  on the stack). Both pristine and patched binaries live in
  `firmware/{pristine,modified}/`, with sha256s and a re-apply recipe in
  `firmware/modified/README.md`. Install path: `/usr/bin/upgrade_app` in a
  modified rootfs.
- **adbd always-on + pre-authorized key** — patched
  `/etc/init.d/S90usb` removes the "app-running?" gate so USB-gadget +
  adbd start at boot. Companion `/adb_keys` file at the rootfs root
  carries the adb public key from `firmware/modified/adb_keys/m5_adbkey.pub`,
  which auto-authorizes the host that owns `firmware/modified/adb_keys/m5_adbkey`
  (install with `cp .../m5_adbkey ~/.android/adbkey`). Together these give
  authenticated ADB over USB as soon as the printer finishes boot.
- **Captured boot pointer** — `firmware/pristine/ota.img` is the 1 MiB
  `ota` partition content: 12 bytes `ota:kernel2\n` + zeros. The SPL
  write path targets this partition directly to flip the boot slot.
- **Built modified rootfs** — `firmware/modified/rootfs.img` is pristine
  rootfs2 repacked with all three patches (patched `upgrade_app`, patched
  `S90usb`, new `/adb_keys`). LZO, blocksize 131072, 1390 inodes,
  62,533,014 B (4.36 MiB headroom in the 64 MiB partition). Round-trip
  verified byte-perfect against sources. Target: SPL-write to LBA 18432
  (inactive slot, 64 MiB). sha256
  `<sha256-redacted>`.
- **Modification route executed [2026-12-08] ✅:** SPL chunked write of
  `firmware/modified/rootfs.img` into the INACTIVE slot at LBA 18432, then
  flip the 1 MiB `ota` partition's text from `ota:kernel2\n` to
  `ota:kernel\n`. Boot came up clean on first try after one hiccup
  (see §8a).

## 8a. SPL writer fix + USB-port wall [2026-12-08]
Two things that nearly derailed the first flash, and the two fixes that
unblocked it.

**Writer corruption from flaky upper TCM.** First full flash wrote a
rootfs to LBA 18432 that mounted cleanly but panicked on
`SQUASHFS error: lzo decompression failed`. Round-trip readback against
`firmware/modified/rootfs.img` (via `pyread_dram`) showed a systematic
pattern: in every 32-LBA (16 KiB) chunk pyflash wrote, the FIRST 28 LBAs
matched the source but the LAST 4 LBAs were stale pre-existing data.
With `TCM_PAYLOAD = 0xb2404000` + 16 KiB chunks, the trailing 2 KiB falls
at `0xb2407800..0xb2407FFF` — inside the flaky upper-TCM region that
`loader/pyread_chunk.py` already caps at 24 blocks for reads. Memory note
`emmc-write-tcm-works` claimed "verified end-to-end for ≤ 16 KiB" but we
never did a full-image round trip; the small-size verifications happened
not to exercise the flaky zone enough to corrupt.
**Fix:** `TCM_CHUNK` in `loader/pyflash.py` dropped from 16 KiB → 14 KiB
(28 blocks, strictly below `0xb2407000`). After the fix, three
start/middle/end 256 KiB readback samples matched byte-for-byte. Boot
succeeded.

**USB-port "wall" was host-side.** The ~83-91-launches-per-power-cycle
wall we built the auto-resume loop (`m5/flash_modified_loop.sh`) around
was actually a flaky USB port on the dev host, not ROM mediator
exhaustion as we'd assumed. After moving the FTDI/printer to a different
port and adding the user to `dialout`, a 200-chunk stress test ran
clean, and the full 62.5 MiB rootfs flashed in **one continuous 78-min
run** of 4362 launches — zero power cycles. The auto-resume loop is
still useful insurance; just don't design around assuming walls.

## 8b. First modified boot [2026-12-08]
UART at 3 Mbaud (`console=ttyS4,3000000n8` from the kernel cmdline the
old boot kernel passes through). Clean boot log in
`logs/uart/first_boot_modified_20261208_000824.log`. Key observations:

- Kernel: `Linux 4.4.94 #67 SMP PREEMPT Thu Dec 8 12:13:59 CST 2022`,
  Buildroot 2020.02.1, MIPS XBurst-II.
- Root mount: `/dev/mmcblk0p2` (our modified squashfs at LBA 18432).
  No SQUASHFS errors.
- USB gadget comes up as `18d1:d002 "Google Nexus 4 (debug)"`, product
  string `composite-demo`, manufacturer `ingenic`. This is the stock
  Ingenic BSP ADB composite.
- `adb devices` showed the printer as `ingenic,x2000_module_base device`
  (authorized immediately, not "unauthorized") — the pre-staged
  `~/.android/adbkey` was accepted by `/adb_keys`.
- `adb shell id` → `uid=0(root) gid=0(root)`. No sudo, no auth prompt.

## 8c. Live-system access via ADB (fast iteration surface)
With the printer booted on the modified rootfs, the write pipeline is no
longer SPL-gated. For anything short of replacing the kernel or rootfs
itself, ADB is now the primary interface.

Host-side setup (one-time):
```
distrobox enter m5dev -- sudo apt-get install -y adb
cp firmware/modified/adb_keys/m5_adbkey ~/.android/adbkey   # if not yet
```

Reading from the device:
```
# full-partition pull straight from block devices (binary-safe)
distrobox enter m5dev -- adb pull /dev/mmcblk0pN local.bin

# live state
distrobox enter m5dev -- adb shell cat /proc/partitions
distrobox enter m5dev -- adb shell cat /proc/mounts
distrobox enter m5dev -- adb shell ps auxf
distrobox enter m5dev -- adb shell netstat -tnlp
```

Writing to the device: `/usr/config` (p7, ext4 rw) and `/usr/data` (p11,
ext4 rw) survive OTA cycles — use for durable mods. `/` is squashfs ro,
can only be modified by writing a new rootfs image into the inactive
slot and flipping `ota`.

Full eMMC backup script: `scripts/adb_full_backup.sh`. First run at
`captures/backup-adb-<yyyymmdd_hhmmss>/` holds pre_gpt + all 11 numbered
partitions + both JEDEC boot partitions, with `sha256sums.txt` alongside.
`adb pull` on `/dev/mmcblk0pN` gives ~12–14 MB/s, so a full card (7.28 GiB)
backs up in ~10–12 min end to end. The RPMB partition returns I/O error
(authenticated-only — expected, RPMB key unknown).

Note: `adb exec-out dd if=/dev/mmcblk0pN` fails with `error: closed`
against this adbd; `adb pull` works where exec-out does not. For reads
that aren't a whole partition (e.g. pre-GPT first 1 MiB), stage to
`/tmp/` on the device first:
```
adb shell "dd if=/dev/mmcblk0 bs=512 count=2048 of=/tmp/pre_gpt.bin 2>/dev/null"
adb pull /tmp/pre_gpt.bin ./pre_gpt.bin
adb shell rm /tmp/pre_gpt.bin
```

## 8d. Next phases (not yet started)
From user's framing on 2026-12-08:
1. **Persistence through OTAs.** Our mods live in the inactive slot.
   An official OTA writes to the inactive slot + flips `ota`, so first
   OTA restores stock. Need a hook that re-applies patches to every
   OTA. Cleanest route: a wrapper around `upgrade_app` installed via
   `/usr/config` (ext4, survives OTA) that writes the OTA to the
   inactive slot like stock, then patches the inactive rootfs *before*
   the slot flip.
2. **Cut Anker's reach (keep print functionality).** pcap one print
   cycle to catalog every outbound endpoint (DNS + MQTT + HTTPS), then
   either DNS/firewall at router or replace client config. Ankerctl
   already has pieces of a local MQTT shim. Mobile-app replacement is
   a separate later step.
3. **Linux ↔ Marlin interface.** Marlin lives on a separate STM32.
   Find the UART/SPI link from Linux, capture a print's wire chatter
   verbatim, diff our rootfs's Marlin image against upstream Marlin for
   this board. Document the Linux-side command schema. Blueprint for
   replacing Marlin flash via STM32 bootloader.
4. **Core-OS replacement (plan only).** Minimum-viable rootfs rebuilt
   from scratch (buildroot/Yocto) that keeps the Marlin interface
   compatible. Target: swap rootfs without changing kernel first.
5. **Distribution for other M5 owners.** Reproducible build pipeline
   that publishes toolchain + guide but NO private keys (each owner
   extracts their own). Covers USB download mode, BOOT bridge, host
   setup, flashing, recovery.

## 8g. Can Anker's MQTT broker be used to push custom firmware to a stock printer? [2026-12-08]
Threat-modeled the OTA trigger pipeline end to end to see if a
non-rooted owner (or outside attacker) could ride the cloud path to
install custom firmware.

**Pipeline:** MQTT "update available" cmd → printer calls
`/v3/hub/ota/get_rom_version` on make-app.ankermake.com → gets S3 URL
+ RSA-OAEP-wrapped AES key → downloads from S3 → AES-decrypts →
unpacks ZIP → `update_cfg_file_verify()` RSA-sig-checks each component
→ writes to inactive slot → flips `ota` → reboots.

**Every step is pinned:**
- **MQTT broker auth**: `make-us.crt` is Anker's self-signed root; no
  CA store to abuse (§8e / [[m5-cert-pinning]]). Impersonating the
  broker requires Anker's CA private key.
- **HTTPS API**: `cert_ca.crt` pins GoDaddy G2. Forging a cert for
  `make-app.ankermake.com` requires owning that DNS record, which an
  attacker doesn't. Even with full DNS control on the local network,
  the cert chain still has to validate.
- **S3 download URL**: Amazon Root CA 1 is widely available, but the
  specific URL served is chosen by Anker's HTTPS API — so this step
  is only hijackable after step 2 is compromised.
- **Component signatures**: `update_cfg_file_verify()` requires an
  RSA-PKCS1v15-SHA256 sig by Anker's private signing key. Bypassing
  requires either that key or our rootfs patch — i.e., already-root.

**Who CAN use this pipeline:**
- Anker themselves — this IS a formal backdoor to every M5 that
  connects to their broker. They control every key, cert, and
  credential in the chain. The mitigation for owners is a local
  broker + cert replacement after rooting.
- An owner who already has root — bind-mount our root over
  `make-us.crt`, stand up a local broker + HTTPS API, push whatever
  we want. This is Phase-3's plan.

**Not ruled out:**
- Memory-safety exploit in `mqtt_data_3dp_json_unpack` or related
  JSON/MQTT parsers inside `maker_app_sample`. Binary is
  dynamically-linked and NOT stripped — a motivated reviewer could
  look for buffer overflows, format-string bugs, or path-traversal.
  This is real exploit-dev work; not the project's primary path.
- A **local-LAN upload channel** we haven't mapped yet. The
  AnkerMake desktop slicer has a local-printer mode. We don't know
  what protocol it uses — could be an unauthenticated LAN endpoint,
  could be P2P-tunneled through the cloud. Worth pcapping a
  slicer-to-printer interaction. If local-LAN control exists with
  weaker crypto than MQTT, it might be a path; if everything goes
  via the cloud, it's not.

## 8f. UART debug console appears to be TX-only [2026-12-08]
Explored "can a stock owner get a root shell via UART with no firmware
mod?" The inittab line `console::respawn:-/bin/sh # GENERIC_SERIAL`
and the live `PID 1031 = -/bin/sh` with stdin/stdout/stderr on
`/dev/console` strongly suggested yes — just connect UART @ 3 Mbaud
and press Enter.

Tested on our rooted printer: **printer → host direction works**
(we receive kernel chatter, ping output, and arbitrary strings written
to `/dev/console` via `adb shell`), but **host → printer direction does
not** (no shell response to any command sent on `/dev/ttyUSB0`, even
with the shell confirmed sleeping on a read).

Most likely cause: the exposed "RX" pad on the M5 debug header is not
actually wired to the SoC's UART RX pin — a common OEM hardening
pattern that lets the factory capture boot/debug output without
exposing a shell. A wiring/polarity issue on our side is also possible
but less likely since printer → host works consistently.

**Implications:**
- The theoretical "no-mod UART root" path does not work on this
  printer without further investigation of the RX routing.
- §8e Tier B stays scoped to pcap + firewall.
- The fastest reproducible path for other owners remains the SPL
  flash (now ~80 min on a healthy USB port, down from ~2.5 h).

To revisit: confirm pad routing against the M5 PCB (ohm-check from
the labeled RX pad back to the SoC's UART4 RX pin), OR scope another
candidate pad on the board for the real RX line.

## 8e. Can this be done on a stock (non-rooted) printer? [2026-12-08]
Question raised when scoping distribution: how much of Phases 2–5 can
be achieved via network-level tricks (DNS spoofing, router firewall,
local MQTT broker) on an unmodified printer? Two tiers map it out:

**Tier A — full liberation (one-time USB-download-mode mod):** what
we've done. Owner shorts BOOT pads once, flashes modified rootfs, gets
persistent adb. After that, every subsequent change is user-space and
no case-opening is needed. Enables all five Phase-list items.

**Tier B — network-only (no case opening):** what a non-rooted user
could plausibly achieve.

Definitely doable without root:
- Pcap inbound/outbound from the printer's switch port — read-only
  observation, full protocol surface eventually documented.
- Router firewall drop of Anker domains — stops cloud telemetry and
  cloud control. Also kills the mobile app and cloud slicing. Local
  slicer → USB stick still works for printing.

**Tested 2026-12-08 — cert handling closes Tier B's MQTT redirect:**
- `/etc/ssl/certs/` on the printer is **empty**. There is no
  general-purpose CA trust store. `strings` shows the binary flips
  `disableDefaultTrustStore`, consistent with this.
- Instead, Anker ships four purpose-pinned cert files in `/usr/bin/`:
    - `make-us.crt` — self-signed root (`CN=ankermake, O=ankermake`,
      valid 2022-05-27 → 2032-05-24). Used near `MQTTClient_connect`.
    - `make-us-qa.crt` — QA variant.
    - `S3_ca.crt` — Amazon Root CA 1, for S3 OTA fetches.
    - `cert_ca.crt` — GoDaddy Secure CA G2, likely for
      `make-app.ankermake.com` HTTPS.
  Plus pinned pubkey RSA PEMs: `fw_pub_key.pem`, `log_pub_key.pem`,
  `model_pub_key.pem` (per-component signing roots).
- Binary uses `CURLOPT_PINNEDPUBLICKEY` / returns
  `CURLE_SSL_PINNEDPUBKEYNOTMATCH` — explicit pubkey pinning, not
  just chain trust.
- Conclusion: a stock printer cannot be redirected to a local MQTT
  broker via DNS spoof + public-CA cert. Impersonating the pinned
  root requires Anker's private key.
- **For rooted printers** the fix is straightforward:
  `mount --bind /usr/config/our_root.crt /usr/bin/make-us.crt` at
  boot, with our own self-signed root on the local broker. The
  bind-mount can live in `/usr/config` (survives OTA); the hook that
  installs it has to be re-applied after every OTA (Phase-2 wrapper).
- Pulled copies: `captures/recon-20261208_003257/certs/`.

Impossible without root (no network-level workaround):
- Persistence across OTAs — the OTA logic is inside the firmware;
  outside observers can't change it.
- Direct `/dev/ttyS5` ↔ Marlin wire taps — tty is local to the SoC.
- Rewriting MQTT topic schema stored in `nvs_app` — writable partition
  but only reachable from on-device code.
- Installing a custom CA into `/etc/ssl` — squashfs ro.
- OS replacement — obvious.

Distribution plan therefore has to be two-tier:
- **Tier A kit**: the toolchain + guide we're building. One session of
  case-opening per owner; after that, local adb forever. Full phase
  roadmap applies.
- **Tier B kit**: protocol docs + router firewall ruleset + local
  slicer workflow. If a cert-validation test on our rooted printer
  comes back weak, Tier B can also include a DNS-spoof + local-broker
  recipe. Otherwise Tier B is "block Anker and lose app features."

## 8h. Marlin link protocol is standard Marlin ASCII G-code [2026-12-08] ✅

With the daughterboard physically connected after reassembly, the previously
silent Marlin UART (`/dev/ttyS5` on the Linux side, 1 Mbaud) is talking.
15 s strace of `maker_app_sample` fd=5:

- **5 temperature reports** at ~3 s cadence:
  `" T:70.38 /0.00 B:26.90 /0.00 @:0 B@:0\n"`
  (plain Marlin M105-style format: T=hotend / target / B=bed / target / @=hotend PWM / B@=bed PWM)
- **1 DEBUG line + endstop state**:
  `"echo: DEBUG:23 0 0 0 1999 1749 endstop:0 0 0 0 0 0 0\n"`
- **Zero writes** from maker_app_sample during idle — Marlin is in
  self-report mode (M155 auto-report cadence), host only transmits when
  the user triggers an action.

### Implications
- **No binary protocol to reverse.** The Linux-side command schema is
  "write ASCII G-code line, read ASCII response line." Standard Marlin.
- Capture file: `captures/marlin-trace-20261208/marlin-strace-15s.txt`
  (677 KB raw strace, 60+ unique response-line fragments).
- Baud confirmed 1,000,000 by `stty -F /dev/ttyS5`.
- `fuser` shows only `maker_app_sample` holds /dev/ttyS5. To write our
  own G-code we'd either need to kill maker_app_sample briefly, use a
  shared-tty wrapper, or go through the mainboard's dbus IPC (which
  maker_app_shell exposes).
- Next: 180 s strace during user LCD interaction to capture the
  high-level command → G-code mapping (preheat button → `M104 S200\n`
  etc.).

## 8i. maker_app.log decryption SOLVED [2026-12-08] ✅

Encryption format reverse-engineered from `libzzlog.so`
(`elog_key_block_generate`, `elog_ct_block_generate`, `elog_aes128_cbc_pkcs5_dec`).

**File layout:**
```
[  0..  8)   magic           = ef5c 0001 0000 0100
[  8..264)   RSA-wrapped key = 256 bytes (random 32-byte AES key encrypted
                               with /usr/bin/log_pub_key.pem — escrow)
[264.. end)  ciphertext blocks of:
               [8 bytes: f1 c0 00 00  size32_BE] + size bytes AES ciphertext
             each block: AES-128-CBC with PKCS5 padding, up to 71 bytes
             plaintext per block (last byte is pad length 1..16).
```

**Keys:**
- The 32-byte `.log.key` file holds the plaintext key material.
- `key = log.key[0:16]`, `iv = log.key[16:32]`.
- Same (key, iv) across all records in one log file — IV is **not**
  reset per record cycling-wise; each block is its own independent CBC
  chain re-starting from the same static IV.
- Works identically for `maker_app.log`, `maker_ak_wifi.log`,
  `maker_upgrade.log` (same libzzlog scheme, their own `.key` files).

**Decrypter:** `scripts/decrypt_maker_app_log.py <log> <key> [-o out]`

**Decoded 7.2 MB live log → 73 324 lines, 6.5 MB plaintext.**

### What's in there
Modules: `SYSTEM`, `MARLIN`, `MQTT`, `OTA`, `P2P`, `GUI`, plus source
file:line references, e.g.:
```
[2026-12-08 02:37:29] I - MARLIN  [send_line:141] - => @G0 Z-10.0 F1800*3434
[2026-12-08 02:37:29] I - MARLIN  [urc_handler_entry:412] - <= ok
[2026-12-08 02:32:33] I - OTA     [upgrade_task_entry:138] - begin
[2026-12-08 02:32:34] I - MQTT    [zz_mqtt_combination_data_3dp_json_packet:786] - xdata len:224...
```

Every Marlin command sent and every response received is in the log —
makes raw UART sniffing unnecessary for 90% of protocol work.

## 8j. Linux ↔ Marlin protocol fully decoded [2026-12-08] ✅

Confirmed live with daughterboard connected and user interactively
jogging via the LCD touchscreen.

**Transport:** `/dev/ttyS5` @ 1 000 000 baud, held by `maker_app_sample`.

**Command framing** (host → Marlin, from `MARLIN.send_line:141`):
```
@<gcode>*<CRC4>\n
```
- `@` prefix (Anker addition; stock Marlin doesn't use this)
- `*<4-hex-char CRC>` suffix (likely CCITT-16 XMODEM style; TBD)
- `\n` terminator

**Response** (Marlin → host, logged by `urc_handler_entry:410/412/414`):
- `<: ...` = multi-line reply data (e.g. M114 coordinates)
- `<= ok` = command accepted
- `<= +ringbuf:N,328,M` = Anker-custom command-queue status
- Pushed asynchronously:
  - `echo: DEBUG:23 0 0 0 1999 1749 endstop:0 0 0 0 0 0 0`
  - `T:36.20 /0.00 /0, B:26.70 /0.00 /0` (via M155 auto-report)

**Jog capture (verbatim from live log):**
```
=> @G91*0142            # relative mode
=> @G0 X10.0 F3000*9F38 # X+10mm at 3000mm/min
=> @G90*1163            # back to absolute
=> @G28 X Y Z*C577      # home all
=> @M114*E5FC           # get position
<: X:117.00 Y:117.00 Z:10.00 E:0.00 Count X:14976 Y:14976 Z:4000
```

**Anker's full G/M-code vocabulary** (19 unique codes observed in a
live session): `G0, G28, G90, G91`, `M17, M82, M83, M104, M114, M116,
M155, M221, M290, M420`, plus Anker extensions `M3003 V334, M3011 S1,
M3035 H0`. Stock Marlin interpreters understand all of G/M0–M420;
Anker's M3003/M3011/M3035 are custom and likely power/filament/
calibration-related.

**Implication for Phase 5 (core-OS replacement):** since the Linux side
only ever speaks standard-ish ASCII G-code, a replacement OS or app
only needs a standard Marlin serial driver plus Anker's `@...*CRC`
wrapper. No proprietary binary RPC to reimplement. The M3xxx extensions
are optional — core print functionality should work without them.

## 8k. Marlin firmware identification [2026-12-08] ✅

The M5 ships **three** independent MCU firmwares, bundled into the OTA
package as `upgrade_tmp/{marlin,boost,nozzle}/vX.Y.Z/*_firmware.bin`:

| MCU | Firmware | Location | Role |
|---|---|---|---|
| Linux SoC | rootfs.squashfs + xImage | eMMC slots | app/UI/network |
| Marlin board | `marlin_firmware.bin` v3.2.2 | STM32F407VGT6 | motion + heaters |
| Nozzle | `nozzle_firmware.bin` v1.0.43 | smaller STM32 in hot-end | filament sense, nozzle heat PWM |
| Boost | `boost_firmware.bin` v3.1.25 | unclear | likely power board |

### Marlin binary facts
From `strings` on `decrypted-firmware/zip-contents/upgrade_tmp/marlin/v3.2.2/marlin_firmware.bin`:

- **MCU:** STM32F407VGT6 with CCM (192 KiB flash variant)
- **Framework:** PlatformIO `framework-arduinoststm32` (standard Arduino)
- **Build:** `FIRMWARE_NAME:Marlin V8111_V3.2.2 (Oct 12 2024 20:23:05)`
- **Protocol:** `PROTOCOL_VERSION:1.0`
- **Source URL claimed:** `github.com/MarlinFirmware/Marlin` (upstream)
- **EEPROM layout version:** V84 (Marlin 2.0.x era)
- **Linear Advance:** enabled
- **UUID:** `cede2a2f-41a2-4748-9b12-c55c62f367ff`
- **Bootloader:** `ANKER_V8111_BOOT_V1.0.3`, two-stage (`enter boot2`)
- **Dev host:** `/home/wz/.platformio/...` (one "wz" developer)

### Anker custom M-code vocabulary (static-analyzed)
Beyond M3003/M3011/M3035 that we saw live:
```
M3001..M3010     — various state getters/setters ("M30xx V<n>")
M3011 S1         — nozzle SW version query (routes via Marlin to nozzle MCU)
M3013 W<s>/R<n>  — read/write persistent string?
M3015 S<s>       — set string
M3016 P<n> S<n>  — likely PID autotune or heater config
```

### Marlin board also acts as nozzle gateway
Strings `route:nozzle->ingenic, firmware write`, `nozzle boot wait
timeout`, `OLD_MARLIN_OLD_NOZZLE`/`OLD_MARLIN_NEW_NOZZLE` show that
nozzle firmware OTA goes **Linux → Marlin UART → nozzle UART**. The
Marlin board is not just a motion controller; it's a UART-forwarder for
the nozzle sub-board too.

### Implication for Phase 5 (OS replacement)
- Marlin firmware can be replaced with upstream Marlin 2.x on a
  PlatformIO STM32F407VGT6_CCM target.
- But Anker's Linux app issues `M3011 S1*098D` and `M3003 V<n>` during
  boot; a replacement firmware must at least ack those without
  erroring, or the UI shows error popups.
- The nozzle MCU cannot be practically replaced without soldering —
  easier to keep the stock nozzle firmware and talk Anker's protocol
  to it.

## 8l. Phase 3 — printer redirected to local MQTT broker [2026-12-08] ✅

End-to-end working: printer talks to our local mosquitto instead of
`make-mqtt.ankermake.com`. Anker is cut out of the loop.

### What it took (2 steps on a rooted printer)

1. **Point the broker URL at us.** Edit the plain-text `nvs_app`:
   ```
   -MqttBroker=ssl://make-mqtt.ankermake.com:8789
   +MqttBroker=ssl://<BACKEND_HOST_IP>:8789
   ```
   `nvs_app` lives on the persistent `/usr/config` partition — no
   rootfs rebuild needed.
2. **Swap the pinned CA.** `make-us.crt` is loaded from
   `/usr/bin/make-us.crt` at MQTT connect time (the pin is the file
   contents, not a hash baked into the binary). Bind-mount our CA
   over it:
   ```sh
   mount --bind /usr/data/override/ca.crt /usr/bin/make-us.crt
   ```
   Works even though rootfs is RO squashfs.

Then kill `maker_app_sample` (daemon respawns it). Within 2 s it
reconnects — our broker logs confirm the CONNACK.

### Local broker (host side)
- `podman run eclipse-mosquitto:latest` with `broker/mosquitto.conf`
- Listens on `:1883` (plaintext, for local tools) and `:8789` (TLS)
- TLS server cert signed by our CA, SAN covers host IP + DNS aliases
- `allow_anonymous true` — accepts the printer's self-presented
  client-id / username / password without checking

Working dir: `$M5_RESEARCH/broker/` (certs + config live there)

### What we saw after connect
From our broker logs (from `podman logs m5-broker`):
```
Received CONNECT from dev_fdm_<REDACTED_check_code>_<PRINTER_SN>
Received SUBSCRIBE: /device/maker/<PRINTER_SN>/command
Received SUBSCRIBE: /device/maker/<PRINTER_SN>/query
Received SUBSCRIBE: /smart/maker/<PRINTER_SN>/command
Received SUBSCRIBE: /server/maker/<PRINTER_SN>/command
Received PUBLISH /phone/maker/<PRINTER_SN>/notice  (289 bytes, q0)
   [repeats every ~3s]
```

### Payload structure (partial)
The `notice` publishes are mostly encrypted but have a plaintext
header:
```
[0..16)   4d4121 01 05 01 02 05 46 c0 01 00 <4B counter>  (constant magic + counter)
[16..52)  ASCII session UUID (36 chars, e.g. <example-session-uuid>)
[52..64)  zeros + length_LE
[64..96)  32-byte constant prefix (likely key schedule / IV derivation)
[96..]    AES ciphertext of the JSON payload
```
The plaintext JSON format is seen in the decrypted maker_app.log
(`zz_mqtt_combination_data_3dp_json_packet:786` logs include the full
plaintext right before encryption). Decrypting the on-wire body
cleanly needs a bit more RE of maker_app_sample — not blocking.

### Persistence gap (TODO)
Both mods are not yet reboot-persistent:
- `/usr/config/param_dir/nvs_app` is persistent (ext4) — **this one
  survives reboot and OTA.**
- The bind-mount is runtime-only and vanishes on reboot.

To make the bind-mount persistent without rebuilding the rootfs,
options:
1. **Host-side autorun** (simplest): a `udev` or `systemd-timer` on
   this host that, when the printer's ADB gadget appears
   (`18d1:d002`), ssh-ins and re-applies the bind-mount within a
   couple of seconds of boot.
2. **Rootfs re-flash** with an additional init script that bind-mounts
   `/usr/data/override/ca.crt` over `/usr/bin/make-us.crt` after S21
   mounts `/usr/data`. ~80 min reflash cost per update.
3. **Overlay the init step** by bind-mounting a modified
   `maker_app_daemon.sh` from `/usr/data` — but the mount itself
   isn't persistent, same chicken-and-egg.

Option 1 is the pragmatic default; option 2 for a user-ready kit.

### Phase 2 fallout (OTA persistence)
With Phase 3 in place, Anker literally cannot reach the printer to
push an OTA — no connection path, no PUBLISH on `/device/.../command`
from them. **This gives us Phase 2 ("preserve mods across OTAs") for
free, as long as Phase 3 stays applied.**

Our own OTA mechanism (so we can push bug-fixed versions of our
mods) is still future work — stand up an Anker-shaped OTA endpoint
that our patched `upgrade_app` will accept.

## 8m. MQTT payload format SOLVED [2026-12-08] ✅

Full wire format reversed from `maker_app_sample` and `libsecurity.so`.

```
[0..12)   magic       "MA!\x01\x05\x01\x02\x05F\xc0\x01\x00"
[12..16)  timestamp   LE32, Unix epoch seconds
[16..52)  UUID        36 ASCII chars, session id
[52..56)  zeros
[56..64)  nonce       LE64, per-message counter
[64..]    AES-256-CBC ciphertext of PKCS7-padded UTF-8 JSON
            key = /usr/config/param_dir/nvs_app's AesKey (32 B)
            iv  = b"3DPrintAnkerMake"  (STATIC — Anker reuses)
```

### How it was found
- `maker_app_sample:0x72c660` is a `.data` symbol `mqtt_aes_iv`.
  Reading it as little-endian words:
  `0x72504433 41746e69 72656b6e 656b614d` → bytes `3DPrintAnkerMake`.
- `libsecurity.so` exports `zz_security_aes256_encrypt/decrypt` —
  the primitives.
- `maker_app_sample:0x4fb1f8` is `mqtt_data_3dp_json_unpack.constprop.7`
  — the unpacker that walks header + decrypt.
- Live payload from `/phone/maker/<SN>/notice`, decrypted from offset
  `0x40` with the above (key, IV), yields clean JSON matching the
  plaintext seen in maker_app.log.

### Codec
`firmware/reference/scripts/mqtt-setup/mqtt_payload_codec.py` does
both directions. Verified round-trip.

### Implication
Full bidirectional ownership of the control plane:
- Can read every packet the printer publishes — status, errors, OTA
  acks, P2P negotiation.
- Can send any payload the printer would accept — simulate the mobile
  app, trigger print starts, issue `M3xxx` commands by proxy.

Safety: command-type guessing can move the gantry into obstacles.
Enumerate commandTypes from the printer's own decrypted log before
attempting new ones.

## 8n. v2 rootfs flashed via ADB, persistence proven [2026-12-08] ✅

Found a much faster path than the SPL/BOOT-pad rewrite we had planned.
Because we have `adb` root, writing to the **inactive** eMMC slot is
just a block-device `dd` from userspace.

### Total flash time: ~15 seconds, no BOOT-pad bridging required

```
adb push rootfs.v2.img → /usr/data/upgrade/flash-stage/...    # ~8 s
adb shell 'dd if=... of=/dev/mmcblk0p4 bs=1M conv=fsync'      # ~6 s
adb shell 'dd if=... of=/dev/mmcblk0p5 ...'                   # ota ptr flip
adb shell reboot                                               # ~15 s to ADB back
```

Followed by automatic re-connect. Compared with the 80 min SPL rewrite
via BOOT pads, this is a 300× speedup for any iteration on the modded
rootfs. We only need the SPL path when neither slot has a working
kernel+rootfs anymore (bricked-and-can't-boot recovery).

### Slot state after

| Slot | Partition | Contents |
|---|---|---|
| 1 (previously active) | p1 kernel + p2 rootfs | v1 (mods but no S22) — backup |
| 2 (now active)        | p3 kernel2 + p4 rootfs | **v2** (mods + S22override_mqtt_cert) |
| p5 ota pointer        | `ota:kernel2\n`  |

Pristine rootfs2 is overwritten but we still have `pristine_rootfs2.img`
in `unmodified-backup/` to restore via another adb-dd if needed.

### S22 observed working
`mount | grep make-us.crt` after each reboot now shows the bind-mount
before `maker_app_sample` starts. The MQTT redirect is fully
automatic — power-cycle, printer connects to our broker, nothing else
needed.

### Caveat (worth remembering)
`/tmp` on the printer is tmpfs capped at 36 MiB. Push large transient
payloads to `/usr/data/upgrade/` instead (ext4, 7 GiB free), then
`rm` when done.

## 9. (section redacted — contained device-specific identifiers)

