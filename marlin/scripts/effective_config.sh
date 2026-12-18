#!/bin/sh
# (macros.h trips some preprocessor errors outside a real build; they do
# not affect the dumped macros.)
# Print the settings a Marlin configuration actually defines, after its own
# #if blocks are resolved: one "NAME value" line per macro, sorted.
#
# Usage: effective_config.sh MARLIN_DIR CONFIG_DIR [PRE_INCLUDE...]
#   MARLIN_DIR  the tree's Marlin/ folder
#   CONFIG_DIR  folder holding Configuration.h and Configuration_adv.h
#   PRE_INCLUDE extra headers included before the configuration (Anker's
#               tree needs src/inc/ANKER_Config.h)
set -eu
marlin=$(cd "$1" && pwd); cfg=$(cd "$2" && pwd); shift 2
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
{
  for h in "$@"; do echo "#include \"$marlin/$h\""; done
  echo "#include \"$marlin/src/core/macros.h\""
  echo "#include \"$marlin/src/core/boards.h\""
} > "$tmp/base.h"
cp "$tmp/base.h" "$tmp/full.h"
{
  echo "#include \"$cfg/Configuration.h\""
  echo "#include \"$marlin/src/core/drivers.h\""
  echo "#include \"$cfg/Configuration_adv.h\""
} >> "$tmp/full.h"
pp() { { g++ -std=gnu++17 -E -dM -x c++ -I"$marlin" -I"$marlin/src" "$1" 2>/dev/null || true; } | sed 's/^#define //' | sort; }
pp "$tmp/base.h" > "$tmp/base.txt"
pp "$tmp/full.h" > "$tmp/full.txt"
comm -13 "$tmp/base.txt" "$tmp/full.txt" | grep -v -E '^(_|CONFIGURATION_H_VERSION|CONFIGURATION_ADV_H_VERSION|CONFIG_EXAMPLES_DIR)' 
