#!/usr/bin/env python3
"""Motion checks on the M5's Marlin board: homing, repeated frames, pause,
resume, stop and queue fill. No heat, no extrusion, no Z moves after homing.

Run only with someone watching the printer and the bed clear.

Usage: marlin_motion_check.py <dir of anker_mcode_probe.py>
Prints every received line with a timestamp, plus step markers.
"""
import re
import sys
import time

sys.path.insert(0, sys.argv[1])
import anker_mcode_probe as p  # noqa: E402

ALLOWED = {"G28", "G90", "G91", "G1", "G4", "M114", "M105", "M400",
           "M2021", "M2022", "M2023", "M2024", "M2025"}
XY_MIN, XY_MAX, REL_MAX, F_MAX = 20.0, 215.0, 20.0, 3000.0

QUEUE_FILL = ",".join(["M105"] * 200)

# (name, commands in one frame, seconds to listen afterwards)
STEPS = [
    ("baseline", ["M114"], 2),
    ("home", ["G28"], 15),
    ("ringbuf during homing", ["M2021"], 75),
    ("position after homing", ["M114"], 2),
    ("relative mode", ["G91"], 1),
    ("move +10 X", ["G1 X10.000 Y0.000 F1200"], 3),
    ("same move again", ["G1 X10.000 Y0.000 F1200"], 3),
    ("wait", ["M400"], 5),
    ("position: +10 or +20?", ["M114"], 2),
    ("absolute mode", ["G90"], 1),
    ("two slow moves", ["G1 X60 Y60 F600", "G1 X170 Y170 F600"], 2),
    ("pause", ["M2022"], 15),
    ("position while paused", ["M114"], 2),
    ("queue while paused", ["M2021"], 2),
    ("resume", ["M2023"], 20),
    ("wait after resume", ["M400"], 30),
    ("position after resume", ["M114"], 2),
    ("two slow moves again", ["G1 X60 Y60 F600", "G1 X170 Y170 F600"], 2),
    ("stop", ["M2024"], 8),
    ("position after stop", ["M114"], 2),
    ("queue after stop", ["M2021"], 2),
    ("dwell 15 s", ["G4 S15"], 1),
    ("queue 200 x M105", [QUEUE_FILL], 1),
    ("queue 200 more", [QUEUE_FILL], 1),
    ("queue when full", ["M2021"], 1),
    ("clear", ["M2025"], 3),
    ("queue after clear", ["M2021"], 20),
    ("final position", ["M114"], 2),
]


def check(cmd: str, relative: bool) -> None:
    word = cmd.split()[0]
    if word not in ALLOWED:
        raise SystemExit(f"refusing {cmd!r}")
    if word != "G1":
        return
    for f in cmd.split()[1:]:
        axis, v = f[0], float(f[1:])
        if axis in "ZE":
            raise SystemExit(f"refusing Z/E move {cmd!r}")
        if axis == "F" and v > F_MAX:
            raise SystemExit(f"refusing fast move {cmd!r}")
        if axis in "XY" and relative and abs(v) > REL_MAX:
            raise SystemExit(f"refusing long relative move {cmd!r}")
        if axis in "XY" and not relative and not XY_MIN <= v <= XY_MAX:
            raise SystemExit(f"refusing out-of-bounds move {cmd!r}")


def main() -> int:
    relative = False
    for _, cmds, _ in STEPS:
        for c in ",".join(cmds).split(","):
            check(c, relative)
            relative = {"G91": True, "G90": False}.get(c, relative)

    lc, reader = p.LifeCycle(), p.Reader()
    t0 = time.time()
    buf = b""

    def pump(seconds: float) -> None:
        nonlocal buf
        end = time.time() + seconds
        while time.time() < end:
            try:
                buf += reader.q.get(timeout=0.1)
            except Exception:
                continue
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                text = line.decode("ascii", "replace").rstrip()
                if text.strip():
                    print(f"{time.time()-t0:7.2f}   {text}", flush=True)

    try:
        lc.pause()
        p.configure_tty()
        p.drain_rx()
        reader.start()
        pump(1)
        for name, cmds, wait in STEPS:
            payload = ",".join(cmds)
            shown = payload if len(payload) < 60 else payload[:40] + f"... ({len(cmds[0].split(','))} cmds)"
            print(f"{time.time()-t0:7.2f} >>> {name}: {shown}", flush=True)
            p.adb_shell(f"printf '%s\\n' '{p.frame(payload)}' > /dev/ttyS5")
            pump(wait)
    finally:
        reader.stop()
        lc.resume()
    return 0


if __name__ == "__main__":
    sys.exit(main())
