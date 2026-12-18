#!/bin/sh
# Rebuild the port tree from scratch: download Marlin 2.1.3, apply
# patches/m5-port.patch and the M5 configuration.
#
# Usage: scripts/setup.sh        -> work/2.1.3 (pristine) and work/m5 (the port)
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$here/work"
cd "$here/work"
if [ ! -d 2.1.3 ]; then
  curl -sSfL -o 2.1.3.tar.gz https://codeload.github.com/MarlinFirmware/Marlin/tar.gz/2.1.3
  mkdir 2.1.3 && tar -xzf 2.1.3.tar.gz -C 2.1.3 --strip-components=1 && rm 2.1.3.tar.gz
fi
rm -rf m5 && cp -a 2.1.3 m5
cd m5 && git apply -p1 --whitespace=nowarn "$here/patches/m5-port.patch"
python3 "$here/scripts/apply_config.py" "$here/config/m5-settings.txt" Marlin
echo "work/m5 ready"
