#!/bin/sh
# Build the host-side test firmware from the port tree.
#
# Usage: scripts/native.sh [PORT_TREE]   (default work/m5)
# Copies the tree to work/m5-native (without build output), applies
# config/m5-settings.txt then config/m5-native.txt, and builds the
# linux_native environment. Prints the path of the program.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
src=${1:-$here/work/m5}
dst=$here/work/m5-native
mkdir -p "$dst"
rsync -a --delete --exclude .pio --exclude eeprom.dat "$src/" "$dst/"
cp "$here/work/2.1.3/Marlin/Configuration.h" "$here/work/2.1.3/Marlin/Configuration_adv.h" "$dst/Marlin/"
python3 "$here/scripts/apply_config.py" "$here/config/m5-settings.txt" "$dst/Marlin"
python3 "$here/scripts/apply_config.py" "$here/config/m5-native.txt" "$dst/Marlin"
cd "$dst"
"$here/work/.venv/bin/pio" run -s -e linux_native >&2
echo "$dst/.pio/build/linux_native/program"
