# Persistence via a printer-side init script

Reflashes the modified rootfs with one new init script that re-applies
the cert bind-mount after `/usr/data` is mounted at boot.

Once flashed, the printer powers up and self-configures — no admin
host needed.

## What gets added

### `/etc/init.d/S22override_mqtt_cert`

Runs after `S21mount_mmc_ext4` (which mounts `/usr/data`) and well
before `S99maker_app_shell` (which starts `maker_app_sample`).

```sh
#!/bin/sh
#
# If a CA cert has been staged in /usr/data/override/make-us.crt,
# bind-mount it over the rootfs path that the Paho MQTT client pins.
# Idempotent — survives a replay, no-ops if not staged.

OVERRIDE=/usr/data/override/make-us.crt
TARGET=/usr/bin/make-us.crt

case "$1" in
  start)
    [ -s "$OVERRIDE" ] || exit 0
    mount | grep -q " $TARGET " && exit 0
    mount --bind "$OVERRIDE" "$TARGET"
    ;;
  stop)
    mount | grep -q " $TARGET " && umount "$TARGET"
    ;;
  restart|reload)
    $0 stop
    $0 start
    ;;
  *)
    echo "usage: $0 {start|stop|restart}" >&2
    exit 1
esac
exit 0
```

## How to flash

The firmware project
(`$M5_RESEARCH/`) owns the rootfs build.
There it rebuilds the squashfs with the new init script and writes to
the inactive eMMC slot via `pyflash.py` — same procedure that was used
to install the first modified rootfs. See
`ankermake-m5/README.md`. The reflash takes ~80 minutes on a healthy
USB port.

After reflash + boot:

```bash
adb shell 'ls -la /etc/init.d/S22override_mqtt_cert'
adb shell 'mount | grep make-us.crt'
# Expect the bind-mount present on every boot going forward.
```

## Verifying

Power-cycle the printer. Within ~30s of boot:

```bash
adb shell 'mount | grep make-us.crt'
# /dev/mmcblk0p11 on /usr/bin/make-us.crt type ext4 (rw,...)
```

And the broker:

```bash
docker compose logs mosquitto | tail -20
# Received CONNECT from dev_fdm_*_<SN>
```

## If it doesn't come up

The script is a no-op when `/usr/data/override/make-us.crt` is missing,
so the printer will still boot and run — it just won't connect to our
broker (and `maker_app` will keep retrying its configured
`MqttBroker` URL in `nvs_app`). Push the cert and nvs_app via
`push-cert-to-printer.sh` and reboot.
