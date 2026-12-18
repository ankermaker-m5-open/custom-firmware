#!/bin/bash
# revert_to_factory.sh — flip the printer's boot slot pointer back to
# the pristine active slot. Reversible; takes ~5 seconds.
#
# This only flips a pointer; it does not restore any bytes. It is a revert to
# factory ONLY if the slot it selects still holds pristine firmware. An
# adb+dd reflash may have overwritten that slot, so the script hashes the
# slot's rootfs against M5_PRISTINE_ROOTFS_SHA first and refuses on mismatch.
# Set M5_FORCE_REVERT=1 to flip anyway.
#
# Requirements:
#   - printer is up and reachable via ADB (`adb devices` shows it)
#   - you've run scripts/populate-secrets.sh and sourced the env file
#     that it produced (default ~/.m5-env)

set -euo pipefail

# ---- check env ------------------------------------------------------

if [ -z "${M5_PRISTINE_OTA_PTR:-}" ]; then
    echo "err: environment not set up." >&2
    echo "     Run scripts/populate-secrets.sh first, then" >&2
    echo "     source the env file it generates (default ~/.m5-env)." >&2
    exit 1
fi

if [ ! -s "$M5_PRISTINE_OTA_PTR" ]; then
    echo "err: M5_PRISTINE_OTA_PTR=$M5_PRISTINE_OTA_PTR missing or empty" >&2
    exit 2
fi

# ---- optional integrity check --------------------------------------

if [ -n "${M5_PRISTINE_OTA_PTR_SHA:-}" ]; then
    actual=$(sha256sum "$M5_PRISTINE_OTA_PTR" | cut -d' ' -f1)
    if [ "$actual" != "$M5_PRISTINE_OTA_PTR_SHA" ]; then
        echo "err: sha256 mismatch on $M5_PRISTINE_OTA_PTR" >&2
        echo "     expected: $M5_PRISTINE_OTA_PTR_SHA" >&2
        echo "     actual:   $actual" >&2
        echo "     refusing to continue. Re-run populate-secrets.sh if the file is intentionally updated." >&2
        exit 3
    fi
fi

# ---- adb check -----------------------------------------------------

ADB=${ADB:-adb}
command -v "$ADB" >/dev/null || { echo "err: adb not found. Install android-tools-adb." >&2; exit 4; }

echo "[1/4] confirming adb connection"
"$ADB" devices | grep -q 'device$' || {
    echo "err: no adb device. Printer must be booted and USB-connected." >&2
    exit 5
}

# ---- is the target slot really pristine? ---------------------------

target=$(head -c 11 "$M5_PRISTINE_OTA_PTR" | tr -d '\0\n')
case "$target" in
    ota:kernel2) rootfs_part=/dev/mmcblk0p4 ;;
    ota:kernel)  rootfs_part=/dev/mmcblk0p2 ;;
    *) echo "err: $M5_PRISTINE_OTA_PTR is not a boot pointer" >&2; exit 6 ;;
esac

if [ "${M5_FORCE_REVERT:-0}" != 1 ]; then
    if [ ! -s "${M5_PRISTINE_ROOTFS:-}" ] || [ -z "${M5_PRISTINE_ROOTFS_SHA:-}" ]; then
        echo "err: need M5_PRISTINE_ROOTFS and its _SHA to check the target slot." >&2
        exit 7
    fi
    size=$(stat -Lc %s "$M5_PRISTINE_ROOTFS")
    echo "      hashing $rootfs_part on the printer ..."
    on_device=$("$ADB" shell "head -c $size $rootfs_part | sha256sum" | cut -d' ' -f1)
    if [ "$on_device" != "$M5_PRISTINE_ROOTFS_SHA" ]; then
        echo "err: $rootfs_part does not hold your pristine rootfs, so flipping to" >&2
        echo "     $target would not boot factory firmware. Nothing was changed." >&2
        echo "     Restore the pristine images to that slot first (see README.md)." >&2
        exit 8
    fi
fi

# ---- do the write --------------------------------------------------

echo "[2/4] staging pristine ota pointer on the printer"
"$ADB" push "$M5_PRISTINE_OTA_PTR" /tmp/pristine_ota.bin

echo "[3/4] writing it to /dev/mmcblk0p5 (ota partition)"
"$ADB" shell 'dd if=/tmp/pristine_ota.bin of=/dev/mmcblk0p5 bs=1M conv=fsync && sync'

echo "[4/4] verifying write"
"$ADB" shell 'head -c 12 /dev/mmcblk0p5 | od -c | head -1'
echo
echo "    expected: ota:kernel or ota:kernel2 followed by newline"
echo

echo "DONE. Reboot the printer now:"
echo "    $ADB reboot"
echo
echo "Printer boots pristine firmware on next cold start."
