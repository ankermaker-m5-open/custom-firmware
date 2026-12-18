#!/usr/bin/env python3
"""Compare the #define settings of two Marlin configuration files.

Usage: config_defines.py OLD.h NEW.h
Prints one line per setting that differs: enabled/disabled or value.
Settings inside #if blocks are compared by name only (first occurrence wins
for enabled ones), which is enough for Marlin's flat configuration files.
"""
import re
import sys

DEF = re.compile(r'^\s*(//)?\s*#define\s+([A-Za-z_][A-Za-z0-9_]*)(\([^)]*\))?\s*(.*?)\s*$')


def settings(path):
    out = {}
    for raw in open(path, encoding="utf-8", errors="replace"):
        line = raw.rstrip("\r\n")
        m = DEF.match(line)
        if not m:
            continue
        commented, name, args, value = m.groups()
        value = re.sub(r'\s*//.*$', '', value).strip()
        value = re.sub(r'\s+', ' ', value)
        on = not commented
        if name in out and out[name][0] and not on:
            continue  # keep the enabled definition
        if name in out and out[name][0] and on:
            continue  # first enabled one wins
        out[name] = (on, (args or '') + (' ' + value if value else ''))
    return out


def show(s):
    if s is None:
        return "absent"
    on, v = s
    return ("on" if on else "off") + (" " + v.strip() if v.strip() else "")


def main():
    a, b = settings(sys.argv[1]), settings(sys.argv[2])
    for name in sorted(set(a) | set(b)):
        x, y = a.get(name), b.get(name)
        if x == y:
            continue
        if x and y and not x[0] and not y[0]:
            continue  # both disabled: value of a commented example doesn't matter
        print(f"{name}: {show(x)} -> {show(y)}")


if __name__ == "__main__":
    main()
