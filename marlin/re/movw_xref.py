#!/usr/bin/env python3
"""Find the code that uses a string, for builds that load addresses with
movw/movt pairs (the stock M5 firmware does).

Usage: movw_xref.py BIN DISASSEMBLY TEXT...

For each TEXT, finds where its string starts (after the previous NUL), and
lists every `movw rX, #<low 16 bits>` in DISASSEMBLY, with the start of the
enclosing function (the nearest earlier push/stmdb that saves lr).
"""
import re
import sys

BASE = 0x0800C000


def main():
    data = open(sys.argv[1], "rb").read()
    lines = open(sys.argv[2]).read().split("\n")
    for text in sys.argv[3:]:
        off = data.find(text.encode())
        if off < 0:
            print(f"{text!r}: not found")
            continue
        start = off
        while start > 0 and data[start - 1] != 0:
            start -= 1
        addr = BASE + start
        low = addr & 0xFFFF
        end = data.find(b"\0", start)
        print(f"== {data[start:end]!r} at {addr:#x} (movw #{low})")
        pat = re.compile(r"movw\s+\w+, #%d\b" % low)
        for n, l in enumerate(lines):
            if pat.search(l):
                fn = None
                for k in range(n, max(0, n - 4000), -1):
                    if re.search(r"\b(push|stmdb)\b.*\blr\b", lines[k]):
                        fn = lines[k].split(":")[0].strip()
                        break
                print(f"   line {n}: {l.strip()[:60]}   function at 0x{fn}")


if __name__ == "__main__":
    main()
