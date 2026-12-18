#!/usr/bin/env python3
"""Apply a settings list to Marlin's Configuration.h and Configuration_adv.h.

Usage: apply_config.py SETTINGS_FILE MARLIN_DIR

SETTINGS_FILE has one setting per line:

    file NAME = value      # comment     enable NAME with this value
    file NAME on           # comment     enable NAME, keeping the value written there
    file NAME off          # comment     disable NAME
    file new NAME = value  # comment     add a setting upstream does not have
    file all NAME = value  # comment     set every #define of NAME (it sits in
                                          several #if branches)

file is "base" (Configuration.h) or "adv" (Configuration_adv.h). Text after
"#" is kept as the reason in the report. Blank lines and lines starting with
"#" are ignored.

Each NAME must already have exactly one #define line in that file
(commented out or not), unless the line says "new": then it is appended to
the end of the file, inside an "AnkerMake M5" section. A NAME that is
missing, or defined more than once, is an error, so a renamed upstream
setting can never be silently skipped.
"""
import re
import sys
from pathlib import Path

LINE = re.compile(r'^(base|adv)\s+(new\s+|all\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*(=\s*(.*?)|\s+on|\s+off)\s*(#.*)?$')
FILES = {"base": "Configuration.h", "adv": "Configuration_adv.h"}


def parse(path):
    out = []
    for n, raw in enumerate(Path(path).read_text().splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # The value may contain "#" only inside quotes; split the comment off the end.
        m = LINE.match(line)
        if not m:
            sys.exit(f"{path}:{n}: cannot parse: {raw}")
        where, new, name, op, value, _ = m.groups()
        if op.strip() == "on":
            value = ""
            state = "on"
        elif op.strip() == "off":
            value, state = None, "off"
        else:
            state = "on"
        out.append((n, where, (new or "").strip(), name, state, value))
    return out


def define_re(name):
    return re.compile(r'^(\s*)(//\s*)?#define\s+' + re.escape(name) + r'(?![A-Za-z0-9_])(\s*)(.*)$')


def set_line(lines, i, rx, name, state, value):
    indent, _, gap, rest = rx.match(lines[i]).groups()
    comment = ""
    cm = re.search(r'\s//.*$', rest)
    if cm:
        comment = cm.group(0)
        rest = rest[:cm.start()]
    if state == "off":
        lines[i] = f"{indent}//#define {name}{gap}{rest}{comment}".rstrip()
    else:
        # "on" keeps the value already written there; "= v" replaces it.
        body = rest.strip() if value == "" else value
        lines[i] = f"{indent}#define {name}" + (f" {body}" if body else "") + comment


def apply(settings, marlin):
    texts = {k: (Path(marlin) / v).read_text().split("\n") for k, v in FILES.items()}
    appended = {k: [] for k in FILES}
    errors = []
    for n, where, new, name, state, value in settings:
        lines = texts[where]
        rx = define_re(name)
        hits = [i for i, l in enumerate(lines) if rx.match(l)]
        if new == "new":
            if hits:
                errors.append(f"line {n}: {name} marked new but already in {FILES[where]}")
            if state == "on":
                appended[where].append(f"#define {name}" + (f" {value}" if value else ""))
            continue
        if not hits or (len(hits) > 1 and new != "all"):
            errors.append(f"line {n}: {name} has {len(hits)} #define lines in {FILES[where]}; "
                          "fix the name, or write 'all' to set every one")
            continue
        for i in hits:
            set_line(lines, i, rx, name, state, value)

    if errors:
        sys.exit("\n".join(errors))
    for where, extra in appended.items():
        if extra:
            texts[where] += ["", "//", "// AnkerMake M5 settings with no upstream equivalent", "//"] + extra + [""]
    for where, lines in texts.items():
        (Path(marlin) / FILES[where]).write_text("\n".join(lines))


if __name__ == "__main__":
    apply(parse(sys.argv[1]), sys.argv[2])
