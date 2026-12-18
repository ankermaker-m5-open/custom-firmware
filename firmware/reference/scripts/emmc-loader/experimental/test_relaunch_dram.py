#!/usr/bin/env python3
"""Test whether a DRAM payload uploaded between SPL launch #1 and #2
survives launch #2's `sdram_init()` call.

Flow (one power-cycle, three SPL launches, if possible):
  L1: stage=1 — runs sdram_init, returns early.
      -> verify USB & DRAM are now accessible.
  Upload 128 KiB pattern to DRAM at 0xa0100000 (safely above the SPL's
  own 0xDEADBEEF fill at 0xa0000000 and the GPIO snapshot at 0xa0010000).
  Readback-verify.
  L2: stage=1 again — runs sdram_init one more time.
  Readback-verify: does the pattern at 0xa0100000 still match?

If pattern survives: we can do two-launch DRAM writes without any soc.c
changes. If not: we'll gate sdram_init on a magic word.
"""
import os
import sys, time, struct, hashlib
import usb.core

VID, PID = 0xa108, 0xeaef
OUT, IN = 0x40, 0xC0
EP_OUT, EP_IN = 0x01, 0x81
VR_SET_DATA_ADDRESS, VR_SET_DATA_LENGTH, VR_PROGRAM_START1, VR_GET_CPU_INFO = 1, 2, 4, 0
SPL  = os.environ.get("M5_SPL_BIN", os.path.expanduser("~/tools/ingenic-usbboot/spl.bin"))
LOAD, EXEC = 0xb2401000, 0xb2401800
STATUS_ADDR = 0xb2401410
CTL_ADDR    = 0xb2401420
MARKERS     = 0xb2401430
DRAM_SAFE   = 0xa0100000             # 16 MiB above the DEADBEEF fill
RUNNING = 0x11110000
SIZE = 128 * 1024                    # 128 KiB payload


def vout(d, req, val, to=2000):
    d.ctrl_transfer(OUT, req, (val >> 16) & 0xffff, val & 0xffff, None, to)

def bulk_out(d, data, to=30000):
    n = d.write(EP_OUT, data, to)
    if n != len(data): sys.exit(f"short bulk-out {n}/{len(data)}")

def read_mem(d, addr, length, to=20000):
    vout(d, VR_SET_DATA_ADDRESS, addr); vout(d, VR_SET_DATA_LENGTH, length)
    return bytes(d.read(EP_IN, length, to))

def upload(d, addr, data, sub=2048, lbl="RAM"):
    off = 0
    while off < len(data):
        n = min(sub, len(data) - off)
        vout(d, VR_SET_DATA_ADDRESS, addr + off); vout(d, VR_SET_DATA_LENGTH, n)
        bulk_out(d, data[off:off+n])
        off += n
    print(f"  uploaded {lbl} {len(data)} B at {addr:#010x}")

def verify(d, addr, data, sub=2048, lbl="RAM"):
    off = 0
    while off < len(data):
        n = min(sub, len(data) - off)
        got = read_mem(d, addr + off, n)
        if got != data[off:off+n]:
            for i, (a, b) in enumerate(zip(got, data[off:off+n])):
                if a != b:
                    print(f"  {lbl} FIRST MISMATCH @off {off+i}: wrote {b:#04x}, read {a:#04x}")
                    print(f"  wrote: {data[off+i:off+i+32].hex()}")
                    print(f"  read:  {got[i:i+32].hex()}")
                    return False
            print(f"  {lbl} length mismatch")
            return False
        off += n
    print(f"  {lbl} verify {len(data)} B OK")
    return True

def launch(d, spl, stage, start_lba=0, nblocks=0, src=0, arm=0):
    vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)
    vout(d, VR_SET_DATA_ADDRESS, 0xb2401418); vout(d, VR_SET_DATA_LENGTH, 4)
    bulk_out(d, struct.pack("<I", src))
    for off, val in ((0, stage), (4, start_lba), (8, nblocks), (0xc, arm)):
        vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR + off); vout(d, VR_SET_DATA_LENGTH, 4)
        bulk_out(d, struct.pack("<I", val))
    vout(d, VR_PROGRAM_START1, EXEC)

def wait_done(d, budget=20, tag=""):
    t0 = time.time()
    while time.time() - t0 < budget:
        try:
            v = struct.unpack("<I", read_mem(d, STATUS_ADDR, 4, to=1500))[0]
            if v != RUNNING:
                return v, time.time() - t0
        except Exception:
            pass
        time.sleep(0.5)
    sys.exit(f"[halt {tag}] no return in {budget}s")


def main():
    d = usb.core.find(idVendor=VID, idProduct=PID)
    if d is None: sys.exit("device not found")
    ci = bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode()
    print(f"[dev] {ci}")

    spl = open(SPL, "rb").read()

    # L1: stage=1, init + return early
    launch(d, spl, stage=1)
    v, dt = wait_done(d, budget=10, tag="L1")
    print(f"[L1] returned in {dt:.2f}s status={v:#010x}")

    # upload pattern to DRAM_SAFE
    pattern = bytes(((i * 13 + 7) & 0xff for i in range(SIZE)))
    sha_pat = hashlib.sha256(pattern).hexdigest()
    print(f"[up] pattern sha256={sha_pat}  size={SIZE}")
    upload(d, DRAM_SAFE, pattern, lbl="DRAM")
    if not verify(d, DRAM_SAFE, pattern, lbl="DRAM after L1"):
        sys.exit("DRAM immediate readback failed — DRAM not usable")

    # L2: stage=1 again — tests sdram_init idempotency
    launch(d, spl, stage=1)
    v2, dt2 = wait_done(d, budget=10, tag="L2")
    print(f"[L2] returned in {dt2:.2f}s status={v2:#010x}")

    # check pattern still there?
    print(f"[chk] re-verify DRAM @ {DRAM_SAFE:#010x} after L2's sdram_init:")
    ok = verify(d, DRAM_SAFE, pattern, lbl="DRAM after L2")
    if ok:
        print("[PASS] sdram_init is IDEMPOTENT — DRAM payload survives relaunch.")
    else:
        print("[FAIL] sdram_init wiped our DRAM payload — need soc.c skip gate.")


if __name__ == "__main__":
    main()
