# Flashing rootfs.v2 (persistent MQTT-cert override)

**TL;DR:** same procedure as v1. The 62.5 MiB write takes ~80 minutes
on a healthy USB port, continuous, unattended after the initial
BOOT-pad bridge.

## What v2 adds vs v1

- v1: `upgrade_app` RSA bypass + `S90usb` unlocked + `/adb_keys` seeded.
- v2: all of v1 **plus** `/etc/init.d/S22override_mqtt_cert`.

S22 bind-mounts `/usr/data/override/make-us.crt` over
`/usr/bin/make-us.crt` on every boot, which makes the Phase-3 broker
redirect persistent — no host-side auto-apply needed after flashing.

## Before you start

1. Power-off the printer.
2. Make sure your flash host (whichever machine has `loader/pyflash.py`
   and the FT232 + USB-C cable) can see the printer in USB-boot mode
   when BOOT pads are bridged. If this host is in a different room
   from the printer, this is the "move the cord back" step.
3. On the flash host, confirm `pyflash.py` runs clean: `TCM_CHUNK` at
   14 KiB (not 16), WDT auto-reset loop ready. See
   the `TCM_CHUNK` limit in `../scripts/emmc-loader/pyflash.py`.

## Steps

1. **Bridge the BOOT pads** on the Linux PCB (or use the download-mode
   trick you used before). Leave them bridged for the entire flash.
2. **Power on** the printer — it should enumerate as
   `a108:eaef Ingenic USB BOOT DEVICE`.
3. **Flash the new rootfs** to the modified slot (LBA 18432 =
   `rootfs` partition on slot kernel):
   ```bash
   cd $M5_RESEARCH
   python3 loader/pyflash.py 18432 firmware/modified/rootfs.img
   # optional: --verify to md5-check after flash
   ```
   Flash runs ~80 min. The script re-triggers SPL+WDT per 14-KiB
   chunk; no intervention required past the initial BOOT short.
4. **Unbridge BOOT pads.** Power-cycle the printer.
5. **Verify over ADB:**
   ```bash
   adb shell 'ls -la /etc/init.d/S22override_mqtt_cert'
   # should show the new script exists
   adb shell 'mount | grep make-us.crt'
   # if nothing is mounted yet, you haven't pushed a cert into
   # /usr/data/override/make-us.crt — run the push-cert script from
   # ankermake-m5-mqtt
   ```
6. **Push the cert** (if you haven't already) from the broker host:
   ```bash
   cd firmware/reference/scripts/mqtt-setup
   ./scripts/push-cert-to-printer.sh mosquitto/certs/ca.crt <broker-host>
   ```
7. **Power-cycle the printer again** to confirm the bind-mount applies
   automatically on boot:
   ```bash
   adb shell 'mount | grep make-us.crt && echo PERSISTED'
   ```

## Rollback

- To go back to v1 (no cert override): write `rootfs.v1.img` to
  LBA 18432 instead. Any Anker OTA that lands and flips to kernel2
  (pristine) also undoes v2 — recovery is by the normal path.
- To go to pristine: flash the `ota:kernel2` pointer blob from
  `$M5_RESEARCH/unmodified-backup/`.

## Images

| File | sha256 | What |
|---|---|---|
| `rootfs.img` | `<sha256-redacted>` | Current; symlink target for v2 |
| `rootfs.v1.img` | `<sha256-redacted>` | v1 backup |
| `rootfs.v2.img` | `<sha256-redacted>` | v2 explicit copy |
