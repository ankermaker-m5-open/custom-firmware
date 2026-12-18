#!/usr/bin/env bash
# Build the flashable image the way Anker lays out its own firmware files:
#
#   file offset 0x00000  boot2 (ANKER_V8111_BOOT_V1.0.3), runs at 0x0800C000,
#                        copied byte for byte from the stock image
#   file offset 0x34000  the app, linked at 0x08040000 (boot2 jumps there)
#
# Stock boost_firmware.bin v3.1.25 and marlin_firmware.bin v3.2.2 carry the
# same boot2 region (checked below), so whatever path flashes a stock file
# flashes this one the same way.
#
# Usage: scripts/package.sh [STOCK_IMAGE] [OUT]
set -euo pipefail

here=$(cd "$(dirname "$0")/.." && pwd)
stock=${1:-${M5_STOCK_BIN:-${M5_RESEARCH:-$HOME/m5-research}/decrypted-firmware/zip-contents/upgrade_tmp/boost/v3.1.25/boost_firmware.bin}}
app=$here/work/m5/.pio/build/ANKER_M5/marlin_firmware.bin
out=${2:-$here/work/out/marlin_firmware.bin}

boot2_size=$((0x34000))
boot2_sha256=ff037a6392d3bd96   # first 16 hex digits, stock v3.1.25 and v3.2.2
app_max=$((0x08100000 - 0x08040000))

[ -f "$stock" ] || { echo "stock image not found: $stock" >&2; exit 1; }
[ -f "$app" ]   || { echo "app not built: $app (pio run -e ANKER_M5)" >&2; exit 1; }

got=$(head -c "$boot2_size" "$stock" | sha256sum | cut -c1-16)
if [ "$got" != "$boot2_sha256" ]; then
  echo "boot2 region of $stock is not the known one ($got)" >&2
  exit 1
fi

app_size=$(stat -c %s "$app")
if [ "$app_size" -gt "$app_max" ]; then
  echo "app is $app_size bytes; the app region holds $app_max" >&2
  exit 1
fi

# The app's vector table must point into the app region and RAM.
read -r sp reset < <(od -An -tx4 -N8 "$app")
sp=$((16#$sp)); reset=$((16#$reset))
if [ $sp -le $((0x20000000)) ] || [ $sp -gt $((0x20020000)) ] ||
   [ $reset -lt $((0x08040000)) ] || [ $reset -ge $((0x08040000 + app_size)) ]; then
  printf 'app vector table looks wrong: sp=%#x reset=%#x\n' $sp $reset >&2
  exit 1
fi

mkdir -p "$(dirname "$out")"
{ head -c "$boot2_size" "$stock"; cat "$app"; } > "$out"
printf '%s: %d bytes (boot2 %#x + app %d), md5 %s\n' "$out" "$(stat -c %s "$out")" \
  "$boot2_size" "$app_size" "$(md5sum "$out" | cut -c1-32)"
