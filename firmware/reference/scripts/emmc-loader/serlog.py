#!/usr/bin/env python3
"""Minimal background UART logger for the M5 Ingenic console at 3 Mbaud.

Writes every byte to <logfile> with a timestamp at each line break and when
idle for >200 ms. Prints the raw stream to stdout as well. Keep it running
while triggering SPL launches.
"""
import os, sys, termios, time

DEV  = os.environ.get("SERDEV", "/dev/ttyUSB0")
BAUD = int(os.environ.get("SERBAUD", "3000000"))
LOG  = sys.argv[1] if len(sys.argv) > 1 else "serial.log"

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

def ts():
    return time.strftime("%H:%M:%S") + f".{int(time.time()*1000)%1000:03d}"

os.makedirs(os.path.dirname(LOG), exist_ok=True)
logf = open(LOG, "ab", buffering=0)
sys.stderr.write(f"logging {DEV} @ {BAUD} baud to {LOG}\n"); sys.stderr.flush()

fd = None
last_rx = time.time()
need_ts = True
try:
    while True:
        if fd is None:
            try: fd = open_port()
            except OSError:
                time.sleep(0.1); continue
        try:
            b = os.read(fd, 4096)
        except BlockingIOError:
            b = b""
        except OSError:
            os.close(fd); fd = None; logf.write(f"\n[{ts()} RE-OPEN]\n".encode()); continue
        now = time.time()
        if b:
            if need_ts or (now - last_rx) > 0.2:
                logf.write(f"\n[{ts()}] ".encode())
                sys.stdout.buffer.write(f"\n[{ts()}] ".encode())
            logf.write(b)
            sys.stdout.buffer.write(b)
            sys.stdout.flush()
            last_rx = now
            need_ts = b"\n" in b
        else:
            time.sleep(0.01)
except KeyboardInterrupt:
    pass
finally:
    if fd is not None: os.close(fd)
    logf.close()
