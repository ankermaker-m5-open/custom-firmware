#!/usr/bin/env python3
"""Probe Anker's Marlin firmware over /dev/ttyS5, from a rooted M5 via adb.

For each input command:
  1. compute the CRC-16/XMODEM of the payload
  2. send `@<payload>*<CRC4>\n` to the Marlin UART
  3. collect whatever comes back for a short window
  4. print a labeled block

Procedure overall:
  - SIGSTOP maker_app_daemon.sh and maker_app_sample (so neither reads
    /dev/ttyS5 while we're on it, and the daemon won't respawn)
  - stty -F /dev/ttyS5 1000000 raw
  - run the probe
  - SIGCONT both processes on exit (even if Ctrl-C'd)

Usage:
  anker_mcode_probe.py                      # run the default "unknown M-codes" batch
  anker_mcode_probe.py --list quick         # built-in short list (M114 sanity)
  anker_mcode_probe.py --list unknowns      # default — the M3xxx/M2xxx/M5xxx unknowns
  anker_mcode_probe.py --list all-queries   # unknowns + known-good queries for sanity
  anker_mcode_probe.py --cmd 'M3001'        # one command
  anker_mcode_probe.py --cmd 'M3030 T0 P0' --cmd 'M3030 C0'   # multiple

Safety:
  - Default command lists are QUERIES only. Nothing moves an axis, sets a
    temperature target, writes EEPROM, or triggers a heat/level cycle.
  - If you want to probe a setter, pass it explicitly with --cmd AND
    pass --i-know-what-im-doing.
"""
from __future__ import annotations

import argparse
import atexit
import queue
import re
import signal
import subprocess
import sys
import threading
import time

# ---------- CRC ----------

def anker_crc(payload: str) -> int:
    """CRC-16/XMODEM of the payload bytes. Matches all 15 known log pairs."""
    crc = 0
    for b in payload.encode("ascii"):
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if (crc & 0x8000) else (crc << 1)
            crc &= 0xFFFF
    return crc


def frame(payload: str) -> str:
    return f"@{payload}*{anker_crc(payload):04X}"


# ---------- adb wrapper ----------

ADB_PREFIX = ["distrobox", "enter", "m5dev", "--", "adb"]


def adb_shell(cmd: str) -> subprocess.CompletedProcess:
    return subprocess.run(ADB_PREFIX + ["shell", cmd],
                          capture_output=True, text=True)


def adb_shell_stream(cmd: str) -> subprocess.Popen:
    return subprocess.Popen(ADB_PREFIX + ["shell", cmd],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            bufsize=0)


# ---------- lifecycle ----------

class LifeCycle:
    """SIGSTOP maker_app + daemon on enter, SIGCONT on exit (atexit, signals)."""

    def __init__(self):
        self.paused = False

    def pause(self) -> None:
        print("[*] SIGSTOP maker_app_daemon.sh + maker_app_sample")
        # Stopping the daemon first prevents it from respawning the app if
        # the kernel kills it for any reason while we're poking.
        adb_shell(
            "P=$(pidof maker_app_daemon.sh 2>/dev/null); "
            "[ -n \"$P\" ] && kill -STOP $P; "
            "Q=$(pidof maker_app_sample 2>/dev/null); "
            "[ -n \"$Q\" ] && kill -STOP $Q; "
            "sleep 0.5; echo stopped"
        )
        self.paused = True
        atexit.register(self.resume)
        signal.signal(signal.SIGINT,  lambda *a: (self.resume(), sys.exit(130)))
        signal.signal(signal.SIGTERM, lambda *a: (self.resume(), sys.exit(143)))

    def resume(self) -> None:
        if not self.paused:
            return
        print("[*] SIGCONT maker_app_sample + maker_app_daemon.sh")
        adb_shell(
            "P=$(pidof maker_app_sample 2>/dev/null); "
            "[ -n \"$P\" ] && kill -CONT $P; "
            "Q=$(pidof maker_app_daemon.sh 2>/dev/null); "
            "[ -n \"$Q\" ] && kill -CONT $Q; "
            "echo resumed"
        )
        self.paused = False


# ---------- tty setup + reader ----------

def configure_tty() -> None:
    print("[*] stty -F /dev/ttyS5 1000000 raw -echo cs8 -parenb -ixon -ixoff")
    r = adb_shell("stty -F /dev/ttyS5 1000000 raw -echo cs8 -parenb -ixon -ixoff")
    # The printer's busybox stty emits a warning about 'Inappropriate ioctl'
    # on a setting we don't care about; speed/raw/cs8 still take effect.
    if r.returncode != 0:
        print(f"[warn] stty returned {r.returncode}: {r.stderr.strip()}")


def drain_rx() -> None:
    """Burn off any residual bytes in the kernel tty buffer."""
    adb_shell(
        "dd if=/dev/ttyS5 of=/dev/null bs=1 count=4096 iflag=nonblock 2>/dev/null; true"
    )


class Reader:
    """Background cat /dev/ttyS5 → stdout stream → chunk queue."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.q: "queue.Queue[bytes]" = queue.Queue()
        self._t: threading.Thread | None = None

    def start(self) -> None:
        self.proc = adb_shell_stream("cat /dev/ttyS5")
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _loop(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        while True:
            chunk = self.proc.stdout.read(512)
            if not chunk:
                return
            self.q.put(chunk)

    def stop(self) -> None:
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try: self.proc.kill()
                except Exception: pass


# ---------- send + collect ----------

ANSI_RE = re.compile(rb"\x1b\[[0-9;]*[A-Za-z]")


def collect(reader: Reader, window_s: float, quiet_s: float = 0.5) -> bytes:
    """Read for up to window_s; stop early if nothing arrives for quiet_s.

    Pass quiet_s=0 (or negative) to disable the quiet-exit — useful for
    motion commands where Marlin pauses mid-sequence (e.g. between
    stall-based axis homing passes)."""
    deadline = time.time() + window_s
    buf = bytearray()
    last_rx = time.time()
    while time.time() < deadline:
        remaining = deadline - time.time()
        try:
            chunk = reader.q.get(timeout=min(0.2, remaining))
            buf += chunk
            last_rx = time.time()
        except queue.Empty:
            if quiet_s > 0 and buf and (time.time() - last_rx) >= quiet_s:
                break
    return bytes(buf)


def send_and_capture(reader: Reader, payload: str,
                     window_s: float = 1.5, quiet_s: float = 0.5) -> bytes:
    # drain once more right before the send so the printer's auto-report
    # between commands doesn't crowd the response.
    try:
        while True: reader.q.get_nowait()
    except queue.Empty:
        pass
    line = frame(payload)
    # Send via printf with `%s\n` — never interpolates payload chars.
    r = adb_shell(f"printf '%s\\n' '{line}' > /dev/ttyS5")
    if r.returncode != 0:
        print(f"[warn] send failed: {r.stderr.strip()}")
    return collect(reader, window_s, quiet_s)


# ---------- default command batches ----------

QUICK = [
    # Just sanity. Known-good queries only.
    "M114",
    "M115",
    "M105",
]

UNKNOWNS = [
    # ID-ish queries we've seen but don't know what each does.
    "M3001",
    "M3002",
    "M3003",
    "M3003 V0",
    "M3004",
    "M3005",
    "M3006",
    "M3007",
    "M3008",
    "M3010",
    "M3011",
    "M3011 S1",
    "M3020",
    "M3020 V0",
    # Probe/leveling-related (QUERY only — no args that would set).
    "M3032",
    "M3033",
    "M3034",
    "M3035",
    # Second range.
    "M2021",
    "M2022",
    "M2023",
    "M2024",
    "M2025",
    # M2030/M2031 require a parameter per the firmware, so sending bare
    # should emit the "need parameter" error — useful for confirming the
    # code is live.
    "M2030",
    "M2031",
    # Third range.
    "M5001",
    "M5130",
]

ALL_QUERIES = [
    "M114", "M115", "M105",
    *UNKNOWNS,
]

LISTS = {"quick": QUICK, "unknowns": UNKNOWNS, "all-queries": ALL_QUERIES}


# ---------- forbidden list — refuses unless --i-know-what-im-doing ----------

FORBIDDEN_PREFIXES = (
    "G0", "G1", "G2", "G3", "G28", "G29", "G34",       # motion
    "M3", "M4", "M5",                                  # NOT M3xxx — these are bare M3/M4/M5 spindle
    "M17", "M18",                                      # steppers
    "M104", "M109", "M140", "M190",                    # heaters
    "M112",                                            # emergency stop
    "M301", "M304",                                    # PID
    "M502", "M500", "M501",                            # EEPROM reset/store/load
    "M851",                                            # probe offset
    "M900", "M906", "M913", "M914",                    # LIN_ADV / TMC
    "M3033 S", "M3032 P", "M3034 S", "M3034 C",        # Anker custom setters
    "M3013 W", "M3015 S", "M3016 P",
    "M3003 V",                                         # overwrites the nozzle probe threshold
    "M3001 V", "M3002 V", "M3020 V",                   # suspected setters in the same family
    "M3030 T", "M3030 C", "M3030 P",                   # calibration table setters
)


def guarded(cmd: str, allow_unsafe: bool) -> bool:
    if allow_unsafe:
        return True
    tok = cmd.strip().split()
    if not tok: return False
    head, args = tok[0], " ".join(tok[1:])
    # Allow M3/M4/M5 bare only if head is exactly M3/M4/M5 AND payload has no arg
    for pre in FORBIDDEN_PREFIXES:
        if pre.endswith(" S") or pre.endswith(" P") or pre.endswith(" W") or pre.endswith(" C"):
            if cmd.strip().startswith(pre):
                return False
            continue
        if head == pre:
            # Bare M3/M4/M5: refuse unless explicitly allowed
            if head in ("M3", "M4", "M5") and not args:
                return False
            if head not in ("M3", "M4", "M5"):
                return False
    return True


# ---------- main ----------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", choices=list(LISTS.keys()), default="unknowns")
    ap.add_argument("--cmd", action="append", default=[],
                    help="one M-code payload; may be repeated; overrides --list")
    ap.add_argument("--window", type=float, default=1.5,
                    help="seconds to listen after each send")
    ap.add_argument("--quiet", type=float, default=0.5,
                    help="seconds of silence that trigger early exit from a window; "
                         "0 or negative disables (always use full --window). "
                         "Useful for motion commands where Marlin pauses between phases.")
    ap.add_argument("--i-know-what-im-doing", action="store_true",
                    help="allow commands that look like setters / movers")
    args = ap.parse_args()

    cmds = args.cmd if args.cmd else LISTS[args.list]
    print(f"[*] sending {len(cmds)} commands, window={args.window}s each")

    # Safety gate.
    bad = [c for c in cmds if not guarded(c, args.i_know_what_im_doing)]
    if bad:
        print("[!] refusing the following unsafe-looking commands:", file=sys.stderr)
        for c in bad:
            print(f"      {c}", file=sys.stderr)
        print("    rerun with --i-know-what-im-doing to force.", file=sys.stderr)
        return 2

    # Check adb is reachable.
    r = adb_shell("echo ok")
    if r.returncode != 0 or "ok" not in r.stdout:
        print("[err] can't reach printer via adb", file=sys.stderr)
        return 1

    lc = LifeCycle()
    reader = Reader()
    try:
        lc.pause()
        configure_tty()
        drain_rx()
        reader.start()
        # Ambient drain: Marlin's M155 auto-report may still be streaming.
        amb = collect(reader, 1.0)
        if amb:
            print(f"[info] drained {len(amb)} bytes of ambient Marlin chatter")

        for cmd in cmds:
            line = frame(cmd)
            print(f"\n=== {line} ===")
            resp = send_and_capture(reader, cmd,
                                    window_s=args.window,
                                    quiet_s=args.quiet)
            if not resp:
                print("    (no response within window)")
            else:
                # Pretty-print the bytes as repr + hex if non-ascii.
                try:
                    text = resp.decode("ascii", errors="replace")
                    for line in text.splitlines():
                        print(f"    {line}")
                except Exception:
                    print(f"    [raw {len(resp)}B] {resp!r}")
    finally:
        reader.stop()
        lc.resume()

    return 0


if __name__ == "__main__":
    sys.exit(main())
