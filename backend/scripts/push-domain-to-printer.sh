#!/bin/bash
# Point the printer at our backend for all HTTPS calls.
#
# What this does on the printer:
#   1. Backs up nvs_app once.
#   2. Rewrites the `Domain` line to our backend's PUBLIC_BASE_URL.
#   3. Stages our CA at /usr/data/override/cert_ca.crt (mirrors the
#      `make-us.crt` pattern used by MQTT).
#   4. Bind-mounts our CA over /usr/bin/cert_ca.crt so libcurl trusts
#      backend TLS certs signed by our CA. NOT yet reboot-persistent.
#      The next time we reflash the modified rootfs, S22 will cover both
#      certs — see firmware/modified/rootfs_patches/.
#   5. Restarts maker_app_sample.
#
# Usage:
#   push-domain-to-printer.sh <ca-cert-path> <backend-base-url>
#
# Example:
#   ./push-domain-to-printer.sh ../certs/ca.crt "https://$M5_BACKEND_HOST"

set -euo pipefail

if [ $# -eq 1 ] && [ -n "${M5_BACKEND_HOST:-}" ]; then set -- "$1" "https://$M5_BACKEND_HOST"; fi
if [ $# -lt 2 ]; then
    echo "usage: $0 <ca-cert-path> [backend-base-url]   (URL defaults to https://\$M5_BACKEND_HOST)" >&2
    exit 1
fi

CA_SRC=$1
BASE_URL=$2
ADB=${M5_ADB:-adb}

if [ ! -s "$CA_SRC" ]; then
    echo "[err] CA cert not found or empty: $CA_SRC" >&2
    exit 1
fi

echo "[1/5] adb up?"
$ADB devices | grep -q 'device$' || { echo "[err] no adb device"; exit 1; }

echo "[2/5] staging CA on printer"
$ADB shell 'mkdir -p /usr/data/override'
$ADB push "$CA_SRC" /usr/data/override/cert_ca.crt | tail -1
$ADB shell '[ -f /usr/data/override/nvs_app.orig.backup ] || cp /usr/config/param_dir/nvs_app /usr/data/override/nvs_app.orig.backup'

echo "[3/5] pointing nvs_app Domain at $BASE_URL"
$ADB shell "sed -i 's|^Domain=.*|Domain=$BASE_URL|' /usr/config/param_dir/nvs_app"
$ADB shell 'grep "^Domain=" /usr/config/param_dir/nvs_app'

echo "[4/5] bind-mount over /usr/bin/cert_ca.crt"
$ADB shell '
mount | grep -q /usr/bin/cert_ca.crt && umount /usr/bin/cert_ca.crt 2>/dev/null
mount --bind /usr/data/override/cert_ca.crt /usr/bin/cert_ca.crt
mount | grep /usr/bin/cert_ca.crt
'

echo "[5/5] bouncing maker_app"
$ADB shell 'kill $(pidof maker_app_sample) 2>/dev/null'

echo
echo "DONE. Watch the backend logs — expect an ota_ask from SN=${M5_PRINTER_SN:-<printer SN>}"
echo "within ~15 seconds."
