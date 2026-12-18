#!/usr/bin/env python3
"""Compare two resolved Marlin configurations (output of full_config_macros.sh).

Usage: compare_config.py ANKER.txt PORT.txt NAMES.txt RENAMES.txt

NAMES.txt lists the setting names to check (one per line): the settings
Anker's configuration files define. RENAMES.txt maps old to new names
("OLD NEW" per line) for settings Marlin 2.1 renamed. Prints every name whose
resolved value differs, or that one side lacks.
"""
import re
import sys


def load(path):
    out = {}
    for line in open(path):
        name, _, value = line.rstrip("\n").partition(" ")
        out[name.split("(")[0]] = re.sub(r"\s+", "", value)
    return out


def main():
    anker, port = load(sys.argv[1]), load(sys.argv[2])
    names = [l.strip() for l in open(sys.argv[3]) if l.strip()]
    renames = dict(l.split() for l in open(sys.argv[4]) if l.strip() and not l.startswith("#"))
    for name in names:
        if name not in anker:
            continue  # not active in Anker's build
        new = renames.get(name, name)
        a, p = anker[name], port.get(new)
        if p is None:
            print(f"{name:40} anker={a!r:30} port=(absent as {new})")
        elif a != p:
            print(f"{name:40} anker={a!r:30} port={p!r}")


if __name__ == "__main__":
    main()
