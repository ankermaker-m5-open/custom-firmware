#!/bin/sh
# Write the port's source changes (work/m5 against Marlin 2.1.3) to
# patches/m5-port.patch. Configuration.h and Configuration_adv.h are not in
# the patch: they are generated from config/*.txt by apply_config.py.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
cd "$here/work"
diff -ruN --exclude .pio --exclude eeprom.dat --exclude Configuration.h --exclude Configuration_adv.h \
  2.1.3 m5 > "$here/patches/m5-port.patch" || [ $? -eq 1 ]
grep -c '^+++ ' "$here/patches/m5-port.patch" | sed 's/^/files changed: /'
