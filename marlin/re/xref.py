#!/usr/bin/env python3
"""Find the code in the stock firmware that uses a given string.

Usage: xref.py BIN DISASSEMBLY TEXT [--before N] [--after N]

BIN is the app image (loaded at 0x0800C000). DISASSEMBLY is
`arm-none-eabi-objdump -D -b binary -m arm -M force-thumb
--adjust-vma=0x0800C000 BIN`. For every occurrence of TEXT (as a
NUL-terminated string start), finds the literal-pool words holding its
address and prints the instructions that load them, with context.
"""
import argparse
import re

BASE = 0x0800C000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bin")
    ap.add_argument("dis")
    ap.add_argument("text")
    ap.add_argument("--before", type=int, default=30)
    ap.add_argument("--after", type=int, default=12)
    a = ap.parse_args()
    data = open(a.bin, "rb").read()
    lines = open(a.dis).read().split("\n")
    needle = a.text.encode()
    starts = []
    i = data.find(needle)
    while i >= 0:
        if i == 0 or data[i - 1] == 0:
            starts.append(i)
        i = data.find(needle, i + 1)
    if not starts:
        print("string not found")
        return
    for off in starts:
        end = data.find(b"\0", off)
        addr = BASE + off
        print(f"== string at {addr:#010x}: {data[off:end]!r}")
        word = addr.to_bytes(4, "little")
        pools = [BASE + p for p in range(0, len(data) - 3, 2) if data[p:p + 4] == word]
        for pool in pools:
            pat = re.compile(r"@ \(0x%x\)" % pool)
            for n, l in enumerate(lines):
                if pat.search(l):
                    print(f"-- load of pool {pool:#010x} at line {n}")
                    for k in range(max(0, n - a.before), min(len(lines), n + a.after)):
                        print(("=> " if k == n else "   ") + lines[k])


if __name__ == "__main__":
    main()
