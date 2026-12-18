#!/bin/bash
# Install the broker's CA on the printer so the printer trusts our broker.
#
# What this does:
#   1. Pushes the chosen CA cert to /usr/data/override/make-us.crt on the
#      printer (ext4, survives reboot and OTA).
#   2. Updates /usr/config/param_dir/nvs_app so MqttBroker points at our
#      broker.
#   3. Bind-mounts our cert over /usr/bin/make-us.crt (where the Paho MQTT
#      pin loads from).
#   4. Restarts maker_app_sample so the new broker URL takes effect.
#
# Requirements:
#   - Rooted printer with adbd on VID:PID 18d1:d002 and adb in $PATH (or in
#     a distrobox named m5dev — override with M5_ADB="distrobox enter m5dev -- adb").
#   - A CA cert file (for Let's Encrypt, the ISRG Root X1 PEM).
#
# Usage:
#   ./push-cert-to-printer.sh <ca-cert-path> <broker-host-or-ip> [port]
#
# Examples:
#   # Production, Let's Encrypt-signed broker at mqtt.example.com:8789
#   ./push-cert-to-printer.sh /etc/pki/isrg-root-x1.pem mqtt.example.com
#
#   # Dev broker on this LAN
#   ./push-cert-to-printer.sh ../mosquitto/certs/ca.crt <BACKEND_HOST_IP>

set -euo pipefail

if [ $# -eq 1 ] && [ -n "${M5_BROKER_HOST:-}" ]; then set -- "$1" "$M5_BROKER_HOST"; fi
if [ $# -lt 2 ]; then
    echo "usage: $0 <ca-cert-path> [broker-host-or-ip] [port]   (host defaults to M5_BROKER_HOST)" >&2
    exit 1
fi

CA_SRC=$1
BROKER=$2
PORT=${3:-8789}

ADB=${M5_ADB:-adb}

if [ ! -s "$CA_SRC" ]; then
    echo "[err] CA cert not found or empty: $CA_SRC" >&2
    exit 1
fi

if ! openssl x509 -in "$CA_SRC" -noout -subject >/dev/null 2>&1; then
    echo "[err] $CA_SRC is not a PEM certificate. If your real cert comes" >&2
    echo "      as a full chain, extract just the ROOT CA (last cert in" >&2
    echo "      the chain) and point at that PEM." >&2
    exit 1
fi

echo "[1/5] CA to install:"
openssl x509 -in "$CA_SRC" -noout -subject -issuer -dates | sed 's/^/      /'

echo "[2/5] confirming adb connection"
$ADB devices | grep -q 'device$' || {
    echo "[err] no adb device. Printer must be booted and USB-connected." >&2
    exit 1
}

echo "[3/5] pushing CA to /usr/data/override/make-us.crt"
$ADB shell 'mkdir -p /usr/data/override'
$ADB push "$CA_SRC" /usr/data/override/make-us.crt | tail -1
# Also back up the original nvs_app once.
$ADB shell '[ -f /usr/data/override/nvs_app.orig.backup ] || cp /usr/config/param_dir/nvs_app /usr/data/override/nvs_app.orig.backup'

echo "[4/5] pointing nvs_app at $BROKER:$PORT"
# Edit nvs_app in place on the printer (sed via adb shell).
$ADB shell "sed -i 's|^MqttBroker=.*|MqttBroker=ssl://$BROKER:$PORT|' /usr/config/param_dir/nvs_app"
$ADB shell 'grep "^MqttBroker=" /usr/config/param_dir/nvs_app'

echo "[5/5] bind-mount + restart maker_app"
$ADB shell '
# unmount any stale override first (idempotent)
mount | grep -q /usr/bin/make-us.crt && umount /usr/bin/make-us.crt 2>/dev/null
mount --bind /usr/data/override/make-us.crt /usr/bin/make-us.crt
mount | grep /usr/bin/make-us.crt
# bounce maker_app — daemon script respawns it with new nvs_app
kill $(pidof maker_app_sample) 2>/dev/null
'

echo
echo "DONE. Watch your broker logs — expect a CONNACK from"
echo "    dev_fdm_*_${M5_PRINTER_SN:-<printer SN>}"
echo "within ~5 seconds."
echo
echo "NOTE: the bind-mount does NOT survive a printer power-cycle. For"
echo "persistent on-boot application, see ../printer/README.md."
