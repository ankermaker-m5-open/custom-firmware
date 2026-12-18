# Fast system reflash over adb (~15 s)

For any printer that already boots a rooted rootfs. Always write the slot that
is **not** running.

```bash
ADB=${M5_ADB:-adb}
IMG=rootfs.img

# 1. Which slot is running? ota:kernel = p1+p2, ota:kernel2 = p3+p4
$ADB shell 'head -c 12 /dev/mmcblk0p5'

# 2. Stage on /usr/data. /tmp is RAM and too small.
$ADB shell 'mkdir -p /usr/data/upgrade/flash-stage'
$ADB push "$IMG" /usr/data/upgrade/flash-stage/rootfs.img
$ADB shell 'sha256sum /usr/data/upgrade/flash-stage/rootfs.img'; sha256sum "$IMG"

# 3. Write the idle rootfs: p4 if ota:kernel is running, p2 if ota:kernel2
PART=/dev/mmcblk0pN      # set this deliberately
$ADB shell "dd if=/usr/data/upgrade/flash-stage/rootfs.img of=$PART bs=1M conv=fsync && sync"

# 4. Verify before switching
$ADB shell "head -c $(stat -c %s "$IMG") $PART | sha256sum"

# 5. Point the boot pointer at that slot: "ota:kernel" for p2, "ota:kernel2" for p4
NEXT=ota:kernelX         # set this deliberately
printf '%s\n' "$NEXT" > ptr.bin && truncate -s 1M ptr.bin
$ADB push ptr.bin /tmp/ptr.bin
$ADB shell 'dd if=/tmp/ptr.bin of=/dev/mmcblk0p5 bs=1M conv=fsync && sync'

# 6. Clean up and reboot
$ADB shell 'rm /usr/data/upgrade/flash-stage/rootfs.img; reboot'
```

If neither slot boots, recover through USB download mode
(`scripts/recovery/README.md`). Flashing over the last pristine slot means
"revert to factory" needs a restore first.
