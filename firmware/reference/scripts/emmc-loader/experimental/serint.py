#!/usr/bin/env python3
"""Robust SPL/U-Boot interrupter for the M5 Ingenic console @ 3,000,000 8N1.
Reopens the port across FTDI re-enumeration and spams a key through the boot
window to try to drop into U-Boot. Power-cycle the board DURING the window.

Usage: serint.py [secs] [hexkey]   default 30s, key 0x03 (Ctrl-C)
"""
import os, sys, termios, time, select

DEV  = os.environ.get("SERDEV", "/dev/ttyUSB0")
BAUD = int(os.environ.get("SERBAUD", "3000000"))
LOG  = os.path.join(os.path.dirname(os.path.abspath(__file__)), "serial_rw.log")
secs = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
key  = bytes([int(sys.argv[2], 16)]) if len(sys.argv) > 2 else b"\x03"

def open_port():
    fd = os.open(DEV, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    a = termios.tcgetattr(fd)
    a[0] = 0; a[1] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[3] = 0
    bc = getattr(termios, f"B{BAUD}")
    a[4] = a[5] = bc
    a[6][termios.VMIN] = 0; a[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, a)
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd

def decode(buf):
    return "".join((chr(b) if (b in (9,10,13) or 32<=b<127) else ".") for b in buf)

buf = bytearray()
print(f"INTERRUPT {key!r} on {DEV}@{BAUD} for {secs:.0f}s -- POWER-CYCLE THE BOARD NOW", flush=True)
start = time.time(); fd = None; last = 0.0; first = None
while time.time() - start < secs:
    if fd is None:
        try: fd = open_port()
        except OSError:
            time.sleep(0.05); continue
    now = time.time()
    if now - last > 0.015:
        try: os.write(fd, key)
        except OSError:
            try: os.close(fd)
            except OSError: pass
            fd = None; continue
        last = now
    try:
        r,_,_ = select.select([fd], [], [], 0.01)
    except OSError:
        try: os.close(fd)
        except OSError: pass
        fd = None; continue
    if r:
        try: c = os.read(fd, 4096)
        except OSError:
            try: os.close(fd)
            except OSError: pass
            fd = None; continue
        if c:
            if first is None:
                first = now; print(f"  ...rx started at +{now-start:0.1f}s", flush=True)
            buf += c
# linger read (stop spamming)
end = time.time() + 3
while time.time() < end and fd is not None:
    try:
        r,_,_ = select.select([fd], [], [], 0.2)
        if r:
            c = os.read(fd, 4096)
            if c: buf += c
    except OSError:
        break
try:
    if fd is not None: os.close(fd)
except OSError: pass

with open(LOG, "wb") as f: f.write(buf)
print(f"\n=== total {len(buf)} bytes (raw: {LOG}) ===")
print("=== DECODED (last 6000 chars) ===")
t = decode(buf)
print(t[-6000:])
