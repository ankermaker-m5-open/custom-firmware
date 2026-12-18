#!/bin/sh
# Dump every macro Marlin defines once MarlinConfig.h is fully resolved
# (configuration, conditionals, pins), sorted, one "NAME value" per line.
# Uses the host-side LINUX HAL headers so no MCU toolchain is needed; the
# target board's pin file still applies. Errors from target checks are
# ignored; they do not stop the macro dump.
#
# Usage: full_config_macros.sh TREE   (TREE holds Marlin/)
set -u
tree=$(cd "$1" && pwd)
{ g++ -std=gnu++17 -E -dM -x c++ -D__PLAT_LINUX__ -D__MARLIN_FIRMWARE__ -DARDUINO \
    -I"$tree/Marlin" -I"$tree/Marlin/src" -I"$tree/Marlin/src/HAL/LINUX/include" \
    "$tree/Marlin/src/inc/MarlinConfig.h" 2>/dev/null || true; } |
  sed 's/^#define //' | grep -v '^_' | sort
