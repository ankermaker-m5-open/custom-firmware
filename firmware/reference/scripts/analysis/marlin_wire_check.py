#!/usr/bin/env python3
"""Send raw wire-level test frames to the M5's Marlin board, queries only.

Prints one block per step. Reuses anker_mcode_probe for pause/resume/reader.

Usage: marlin_wire_check.py <dir of anker_mcode_probe.py> <steps.json>
Steps may only contain M105/M114/M115/M3003/M2021/M155 S0; anything else is refused.
"""
import json
import sys
import time

sys.path.insert(0, sys.argv[1])  # reference/scripts/analysis
import anker_mcode_probe as p  # noqa: E402

STEPS = json.load(open(sys.argv[2]))
SAFE = ("M105", "M114", "M115", "M3003", "M2021", "M155 S0")


def main() -> int:
    for s in STEPS:
        body = s["raw"].split("*")[0].lstrip("@")
        if not all(c.strip() in SAFE for c in body.split(",") if c.strip()):
            print(f"refusing unsafe step {s['name']}", file=sys.stderr)
            return 2
    lc, reader = p.LifeCycle(), p.Reader()
    try:
        lc.pause()
        p.configure_tty()
        p.drain_rx()
        reader.start()
        p.collect(reader, 1.0)
        for s in STEPS:
            try:
                while True:
                    reader.q.get_nowait()
            except Exception:
                pass
            raw = s["raw"]
            fmt = "%s" if s.get("no_newline") else "%s\\n"
            p.adb_shell(f"printf '{fmt}' '{raw}' > /dev/ttyS5")
            if s.get("then_newline_after"):
                time.sleep(s["then_newline_after"])
                p.adb_shell("printf '\\n' > /dev/ttyS5")
            resp = p.collect(reader, s.get("window", 1.5), 0.6)
            print(f"=== {s['name']} ===")
            for line in resp.decode("ascii", "replace").splitlines():
                if line.strip():
                    print(f"    {line.rstrip()}")
    finally:
        reader.stop()
        lc.resume()
    return 0


if __name__ == "__main__":
    sys.exit(main())
