#!/usr/bin/env bash
# Host tests for the port's hardware-free parts. Needs g++ (the m5dev container).
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
src=$here/work/m5/Marlin/src
captures=$here/../firmware/reference/captures/marlin
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
flags=(-std=c++17 -Wall -Wextra -Werror -O1 -g -fsanitize=address,undefined -I"$src")
g++ "${flags[@]}" -DNOZZLE_LINK_STANDALONE \
  "$here/tests/nozzle_link_test.cpp" "$src/feature/anker/nozzle_link.cpp" -o "$out/nozzle_link_test"
"$out/nozzle_link_test"
g++ "${flags[@]}" -DTEMP_WATCH_STANDALONE \
  "$here/tests/temp_watch_test.cpp" "$src/feature/anker/temp_watch_core.cpp" -o "$out/temp_watch_test"
"$out/temp_watch_test" "$captures/temp_watch_lines.txt"
g++ "${flags[@]}" -DHOMING_CORE_STANDALONE -DTEMP_WATCH_STANDALONE \
  "$here/tests/homing_test.cpp" "$src/feature/anker/homing_core.cpp" "$src/feature/anker/temp_watch_core.cpp" \
  -o "$out/homing_test"
"$out/homing_test" "$here/../firmware/tests/fakes/stock/g28.txt"
g++ "${flags[@]}" -DALIGN_CORE_STANDALONE -DTEMP_WATCH_STANDALONE \
  "$here/tests/align_test.cpp" "$src/feature/anker/align_core.cpp" "$src/feature/anker/temp_watch_core.cpp" \
  -o "$out/align_test"
"$out/align_test" "$captures/m503.txt"
# Stock's serial-switch noise is fixed in the port (replacement-firmware.md, "Fix").
if grep -rn "pin name is invalid" "$src"; then echo "the port must not print 'pin name is invalid'"; exit 1; fi

# Decoded homing values against the captures, M503, the GPL source and the binary
python3 "$here/re/check_homing.py" > "$out/check_homing.txt" || { cat "$out/check_homing.txt"; exit 1; }
tail -1 "$out/check_homing.txt"
