# unmodified-backup — safety net for the M5 modification

Everything needed to put the printer back to pristine factory firmware,
or recover from a failed future modification.

> **Check which slot is still pristine first.** Flipping the pointer restores
> nothing. On the research printer the v2 rootfs was later written over the
> pristine `kernel2`/`rootfs2` slot, so neither slot there is factory any more.
> `revert_to_factory.sh` now hashes the target slot and refuses if it doesn't
> match your pristine rootfs. To go back for real, `dd` `pristine_kernel` and
> `pristine_rootfs` into the inactive slot, then run the script.

## TL;DR — "revert to factory" (printer boots, adb works, target slot pristine)

```
bash revert_to_factory.sh
# then power-cycle the printer
```

That flips the 1 MiB `ota` partition's pointer from `ota:kernel` (our
modified inactive slot) back to `ota:kernel2` (pristine active slot).
Reboot and the printer boots as if we never touched it. ~5 seconds.
No case opening, no SPL, no BOOT pad bridging.

The modified rootfs still lives on disk in the inactive slot (byte-
perfect against `firmware/modified/rootfs.img`). Re-applying the mod
is just flipping the pointer the other way — `flash_modified_firmware.sh`
in `~/m5/` does exactly that.

## Files in this folder

| File | Purpose | Size |
|---|---|---|
| `pristine_ota_pointer.bin` | Literal 1 MiB blob — `ota:kernel2\n` + zeros. Written to LBA 296960 flips boot slot to pristine. | 1 MiB |
| `pristine_kernel2.img` | → `captures/kernel2.img`. Pristine kernel from the active slot, exactly as it is on disk right now at LBA 149504 / p3. Would be needed only if the active-slot kernel ever got corrupted. | 8 MiB |
| `pristine_rootfs2.img` | → `captures/rootfs2.img`. Pristine rootfs from the active slot. LBA 165888 / p4. Same note — only matters if the active rootfs gets damaged. | 64 MiB |
| `pre_gpt.bin` | → first 1 MiB of `/dev/mmcblk0` from `backup-adb-<yyyymmdd_hhmmss>`. Contains the GPT at LBA 1, plus the SPL + u-boot proper that live in LBA 34–2047. If the bootloader ever gets corrupted, this restores it. | 1 MiB |
| `full_emmc_backup` | → `captures/backup-adb-<yyyymmdd_hhmmss>/`. Complete eMMC dump: all 11 partitions + both JEDEC boot partitions. 7.3 GiB. Last-resort full restore. | 7.3 GiB |
| `SHA256SUMS` | Hashes of every non-symlink artifact here, for verification. | – |
| `revert_to_factory.sh` | One-shot script that writes `pristine_ota_pointer.bin` to the ota partition via adb. | – |

(The three big artifacts are symlinks; they live in `captures/` to avoid
duplicating a few hundred MB. If you move this folder elsewhere, resolve
the symlinks or copy the targets across.)

## Recovery scenarios and what to use

### Scenario 1: "it all seems to work, but I want it back to stock"
Easiest. Run `bash revert_to_factory.sh`, power-cycle.
Reversible: to re-enable the mod, flash the modified ota.img back
(flip pointer the other way), same 5-second operation.

### Scenario 2: "adb doesn't come up after a reboot, LCD still works"
Something broke the inactive-slot rootfs, but Linux booted enough that
you can see the printer's UI. You can't reach adb to flip the ota
pointer. Options:
- Remove `/usr/data/disableadb` via UART (if the "RX pad is routed"
  question ever got resolved — see §8f) — doubtful
- Power-cycle a few times; busybox init may auto-recover
- Fall through to Scenario 3

### Scenario 3: "printer won't boot at all"
Need SPL/USB-download mode, same route as the original flash. Short
BOOT pads, re-run `pyflash.py` from `~/m5/` with
`pristine_ota_pointer.bin` targeted at LBA 296960. Reboot without the
BOOT bridge; the pristine active slot (kernel2+rootfs2) comes up stock.

If the pristine slot itself is damaged (never happened in our testing,
but theoretically possible), reflash it from `pristine_kernel2.img`
(to LBA 149504) and `pristine_rootfs2.img` (to LBA 165888).

### Scenario 4: "I think the bootloader is corrupted"
Very unlikely — we never write to the pre-GPT region. But if it
happens, SPL-write `pre_gpt.bin` back to LBA 0..2047 via pyflash
with ALLOW_GPT=1 (refuses otherwise to protect the partition table).

### Scenario 5: nuclear option
Reconstruct the entire eMMC from `full_emmc_backup/` (symlink to the
7.3 GiB adb backup). `scripts/adb_full_restore.sh` would be useful
here (not written yet; follow the same `adb push` → `dd` pattern as
`revert_to_factory.sh`, per partition). Note that the backup captures
the eMMC state at the time of pull, which includes our modifications
in p2 and p5.

## What this folder does NOT contain

- No kernel mods, no user secrets — everything here is either stock
  Anker firmware (byte-copy of what was already on the printer) or
  the trivial "flip boot pointer" blob.
- No RPMB — that partition requires an auth key we don't have. It's
  read-only to us.
- No backup of the *original* inactive slot (p1 kernel + p2 rootfs
  before we overwrote them). We never captured them. If you need
  factory inactive-slot data, pull a copy from another M5 of the
  same firmware version.

## Verification

```
cd unmodified-backup/
sha256sum -c SHA256SUMS
```

Should report 4× `OK`.
