#!/bin/bash
# Full eMMC backup via adb pull.
# Run from m5dev (where adb lives):  distrobox enter m5dev -- bash scripts/capture/adb_full_backup.sh
# Or pass a backup dir:              bash scripts/adb_full_backup.sh /path/to/backup_dir
# Default dest: $M5_BACKUP_DIR (or ~/m5-backup)/backup-adb-<timestamp>/.
set -u

BACKUP="${1:-${M5_BACKUP_DIR:-$HOME/m5-backup}/backup-adb-$(date +%Y%m%d_%H%M%S)}"
mkdir -p "$BACKUP"
cd "$BACKUP"

log() { echo "$(date -u +%H:%M:%S) $*"; }

log "=== starting full eMMC backup to $BACKUP ==="
log "device info:"
adb shell cat /proc/partitions
adb shell cat /proc/mounts > proc_mounts.txt
adb shell ls -la /dev/mmcblk0* > dev_mmcblk.txt

# Pre-GPT (first 1 MiB of mmcblk0) via /tmp staging. adb exec-out dd fails
# with "error: closed" on this adbd; the stage-and-pull pattern works.
log "pre_gpt.bin (1 MiB of mmcblk0 = GPT + SPL + u-boot proper)"
adb shell "dd if=/dev/mmcblk0 bs=512 count=2048 of=/tmp/pre_gpt.bin"
adb pull /tmp/pre_gpt.bin "$BACKUP/pre_gpt.bin" 2>&1 | tail -1
adb shell "rm -f /tmp/pre_gpt.bin"

# All numbered partitions (p1 to p11)
for i in 1 2 3 4 5 6 7 8 9 10 11; do
    name="mmcblk0p$i"
    out="$BACKUP/$name.bin"
    if [ -f "$out" ] && [ -s "$out" ]; then
        log "$name  already pulled, skipping ($(stat -c%s $out) bytes)"
        continue
    fi
    log "$name  pulling..."
    adb pull "/dev/$name" "$out" 2>&1 | tail -1
done

# Boot partitions (JEDEC boot 1 and 2)
for name in mmcblk0boot0 mmcblk0boot1; do
    out="$BACKUP/$name.bin"
    log "$name  pulling..."
    adb pull "/dev/$name" "$out" 2>&1 | tail -1
done

# RPMB (will likely fail — auth-only region, included for completeness)
log "mmcblk0rpmb  attempting (may error)..."
adb pull /dev/mmcblk0rpmb "$BACKUP/mmcblk0rpmb.bin" 2>&1 | tail -1 || true

# Hashes for everything
log "computing sha256..."
sha256sum "$BACKUP"/*.bin > "$BACKUP/sha256sums.txt" 2>/dev/null

log "=== DONE ==="
log "total:"
du -shc "$BACKUP"/*.bin | tail -1
ls -la "$BACKUP"/
