# Persistence via a host-side systemd auto-apply

> Superseded by `mqtt-persistence-reflash.md` (S22 in the v2 rootfs). Only
> needed on a printer still running the v1 rootfs.

If your admin host is the same machine as the broker (or at least on
the same LAN with USB access to the printer), a `systemd` path unit
can re-apply the bind-mount every time the printer reboots.

## How it works

1. `systemd-udevd` detects the printer's ADB gadget — VID:PID
   `18d1:d002`.
2. A `.path` unit fires on that device file appearing.
3. The `.service` unit runs `push-cert-to-printer.sh` with the saved
   CA + broker arguments.

## Files

Install into `/etc/systemd/system/`:

### `m5-cert-reapply.service`

```ini
[Unit]
Description=Re-apply MQTT cert bind-mount to AnkerMake M5 on connect
After=network.target

[Service]
Type=oneshot
# Wait a moment for ADB to settle.
ExecStartPre=/bin/sleep 3
# Adjust paths / args to match your deploy.
ExecStart=/opt/ankermake-m5-mqtt/scripts/push-cert-to-printer.sh \
          /opt/ankermake-m5-mqtt/mosquitto/certs/ca.crt \
          mqtt.example.com
# Harmless if the printer isn't reachable yet — service exits non-zero
# and systemd won't thrash because of RestartPreventExitStatus.
SuccessExitStatus=0 1
```

### `/etc/udev/rules.d/90-ankermake-m5.rules`

```udev
SUBSYSTEM=="usb", ACTION=="add", \
    ATTR{idVendor}=="18d1", ATTR{idProduct}=="d002", \
    TAG+="systemd", ENV{SYSTEMD_WANTS}+="m5-cert-reapply.service"
```

## Install

```bash
sudo cp scripts/push-cert-to-printer.sh /opt/ankermake-m5-mqtt/scripts/
sudo cp docs/persistence-systemd/m5-cert-reapply.service \
        /etc/systemd/system/
sudo cp docs/persistence-systemd/90-ankermake-m5.rules \
        /etc/udev/rules.d/
sudo systemctl daemon-reload
sudo udevadm control --reload
sudo udevadm trigger --action=add
```

Then power-cycle the printer and watch:

```bash
sudo journalctl -u m5-cert-reapply.service -f
docker compose logs -f mosquitto
```

## Caveats

- The script uses `adb`; make sure the `plugdev`/`dialout` group has
  access to the USB node (standard android-tools udev rules handle
  this).
- If your broker host does NOT share a USB bus with the printer (the
  common case for a production broker on a VPS), use the
  `persistence-reflash.md` path instead.
