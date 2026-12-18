#!/usr/bin/env python3
"""Times G4 dwells on the M5's Marlin board. No motion, no heat: only G4,
M105, M2021 (queue query), M2024 (stop) and M2025 (clear) are sent, with a
listen window well past its length, so the closing "+ringbuf"/"ok" is seen
with its timestamp.

Question (custom-firmware/marlin/re/notes.md "Open"): earlier captures read
"G4 of 1 s or more never ends", but their listen windows were shorter than
the dwells.

Usage: marlin_dwell_timing.py <dir of anker_mcode_probe.py> [alone|conditions|queued]
"""
import sys
import time

sys.path.insert(0, sys.argv[1])
import anker_mcode_probe as p  # noqa: E402

ALLOWED = {"G4", "M2021", "M2024", "M2025", "M105"}

# (name, command, seconds to listen afterwards)
SETS = {
    # Each dwell alone on an idle board.
    "alone": [
        ("baseline", "M2021", 2),
        ("dwell 0.5 s", "G4 P500", 4),
        ("dwell 1 s", "G4 P1000", 5),
        ("dwell 2 s", "G4 P2000", 6),
        ("dwell 3 s (P)", "G4 P3000", 7),
        ("dwell 3 s (S)", "G4 S3", 7),
        ("dwell 0 s (S)", "G4 S0", 4),
        ("queue after dwells", "M2021", 2),
        ("clear (ends a dwell still running)", "M2025", 4),
        ("queue after clear", "M2021", 2),
    ],
    # The conditions of the earlier runs that read as hangs: a command queued
    # behind the dwell, a queue query during it, and a stop before it.
    "conditions": [
        ("baseline", "M2021", 2),
        ("dwell 3 s", "G4 S3", 1),
        ("M105 queued behind it", "M105", 8),
        ("dwell 3 s", "G4 S3", 1),
        ("queue query during it", "M2021", 8),
        ("stop while idle", "M2024", 4),
        ("dwell 1 s after a stop", "G4 P1000", 6),
        ("queue after it", "M2021", 2),
        ("dwell 3 s", "G4 S3", 1),
        ("stop during it", "M2024", 8),
        ("queue after it", "M2021", 2),
        ("dwell 1 s after that", "G4 P1000", 6),
        ("clear (ends a dwell still running)", "M2025", 4),
        ("queue after clear", "M2021", 2),
    ],
    # The 2026-12-11 dwell_stuck run: many M105s queued behind the dwell.
    "queued": [
        ("baseline", "M2021", 2),
        ("dwell 3 s", "G4 S3", 0.5),
        ("20 x M105 behind it", ",".join(["M105"] * 20), 8),
        ("dwell 3 s", "G4 S3", 0.5),
        ("100 x M105 behind it", ",".join(["M105"] * 100), 10),
        ("queue after", "M2021", 3),
        ("clear (ends a dwell still running)", "M2025", 4),
        ("queue after clear", "M2021", 2),
    ],
}
STEPS = SETS[sys.argv[2] if len(sys.argv) > 2 else "alone"]


def main() -> int:
    for _, cmds, _ in STEPS:
        for cmd in cmds.split(","):
            if cmd.split()[0] not in ALLOWED:
                raise SystemExit(f"refusing {cmd!r}")
    lc, reader = p.LifeCycle(), p.Reader()
    t0 = time.time()
    buf = b""

    def pump(seconds: float) -> None:
        nonlocal buf
        end = time.time() + seconds
        while time.time() < end:
            try:
                buf += reader.q.get(timeout=0.05)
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
        for name, cmd, wait in STEPS:
            shown = cmd if len(cmd) < 40 else cmd[:20] + "..."
            print(f"{time.time()-t0:7.2f} >>> {name}: {shown}", flush=True)
            p.adb_shell(f"printf '%s\\n' '{p.frame(cmd)}' > /dev/ttyS5")
            pump(wait)
    finally:
        reader.stop()
        lc.resume()
    return 0


if __name__ == "__main__":
    sys.exit(main())
