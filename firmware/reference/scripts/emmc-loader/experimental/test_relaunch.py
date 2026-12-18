#!/usr/bin/env python3
"""Probe whether the Ingenic X2000 ROM accepts multiple PROGRAM_START1 per
power-cycle.

Flow:
  1. Launch SPL with STAGE=1 (SPL returns early after sdram_init + CPM ungate;
     no eMMC I/O).
  2. Confirm SPL returned (status word flipped from RUNNING to a done code).
  3. Probe USB: cpu_info ctrl transfer + DRAM write-and-readback at 0xa0000000.
  4. Re-launch SPL with STAGE=12 and start_lba=0, nblocks=1.
  5. Confirm the 2nd SPL returned and read back the block from DRAM.

If step 4 completes, we have a 2-call pipeline and the DRAM-path write becomes
trivial (launch stage=1, upload payload, relaunch stage=13).
"""
import os
import sys, time, struct
import usb.core

VID, PID = 0xa108, 0xeaef
OUT, IN = 0x40, 0xC0
VR_SET_DATA_ADDRESS, VR_SET_DATA_LENGTH, VR_PROGRAM_START1, VR_GET_CPU_INFO = 1, 2, 4, 0
EP_OUT, EP_IN = 0x01, 0x81

SPL  = os.environ.get("M5_SPL_BIN", os.path.expanduser("~/tools/ingenic-usbboot/spl.bin"))
LOAD, EXEC = 0xb2401000, 0xb2401800
STATUS_ADDR = 0xb2401410
CTL_ADDR    = 0xb2401420
MARKERS     = 0xb2401430
JMARK       = 0xb2401450
DRAM = 0xa0000000
RUNNING = 0x11110000


def vout(d, req, val, to=2000):
    d.ctrl_transfer(OUT, req, (val >> 16) & 0xffff, val & 0xffff, None, to)


def bulk_out(d, data, to=20000):
    n = d.write(EP_OUT, data, to)
    if n != len(data):
        sys.exit(f"bulk-out short {n}/{len(data)}")


def read_mem(d, addr, length, to=20000):
    vout(d, VR_SET_DATA_ADDRESS, addr)
    vout(d, VR_SET_DATA_LENGTH, length)
    return bytes(d.read(EP_IN, length, to))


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
    sys.exit(f"[halt {tag}] SPL never returned within {budget}s")


def main():
    d = usb.core.find(idVendor=VID, idProduct=PID)
    if d is None:
        sys.exit("device not found")
    ci = bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode("ascii", "replace")
    print(f"[dev] {ci}")

    spl = open(SPL, "rb").read()

    # --- LAUNCH 1: upload SPL and run it with STAGE=1 ---
    vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)
    for off, val in ((0, 1), (4, 0), (8, 0), (0xc, 0)):
        vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR + off); vout(d, VR_SET_DATA_LENGTH, 4)
        bulk_out(d, struct.pack("<I", val))
    print(f"[L1 ] SPL {len(spl)} B uploaded, STAGE=1; launching")
    vout(d, VR_PROGRAM_START1, EXEC)
    v, dt = wait_done(d, budget=10, tag="L1")
    print(f"[L1 ] returned in {dt:.2f}s  status={v:#010x}")

    # --- Probe ROM responsiveness after SPL-1 returned ---
    try:
        ci2 = bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 2000)).decode("ascii", "replace")
        print(f"[chk] ROM still alive: cpu_info={ci2!r}")
    except Exception as e:
        print(f"[chk] cpu_info after L1 FAILED: {e}")
        return

    # --- Test DRAM write+readback at 0xa0000000 (should be initialized by SPL-1) ---
    pat = bytes(((i * 7 + 3) & 0xff for i in range(4096)))
    try:
        vout(d, VR_SET_DATA_ADDRESS, DRAM); vout(d, VR_SET_DATA_LENGTH, len(pat)); bulk_out(d, pat)
        got = read_mem(d, DRAM, len(pat))
        if got == pat:
            print(f"[dram] write+readback OK: {len(pat)} B match")
        else:
            print(f"[dram] MISMATCH: first diff at " +
                  next((f"off {i}: wrote {b:#04x}, read {a:#04x}" for i, (a, b) in enumerate(zip(got, pat)) if a != b), "???"))
    except Exception as e:
        print(f"[dram] DRAM test FAILED: {e}")

    # --- LAUNCH 2: re-upload SPL (safer) and run it with STAGE=12, read 1 block ---
    try:
        vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)
    except Exception as e:
        print(f"[L2 ] SPL re-upload FAILED: {e}")
        return
    for off, val in ((0, 12), (4, 0), (8, 1), (0xc, 0)):
        vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR + off); vout(d, VR_SET_DATA_LENGTH, 4)
        bulk_out(d, struct.pack("<I", val))
    print(f"[L2 ] SPL re-uploaded, STAGE=12 start_lba=0 nblocks=1; launching")
    try:
        vout(d, VR_PROGRAM_START1, EXEC)
    except Exception as e:
        print(f"[L2 ] PROGRAM_START1 FAILED: {e}")
        return
    try:
        v2, dt2 = wait_done(d, budget=20, tag="L2")
        print(f"[L2 ] returned in {dt2:.2f}s  status={v2:#010x}")
    except SystemExit as e:
        print(f"[L2 ] {e}")
        return

    # Check the block read at DRAM
    m = struct.unpack("<5I", read_mem(d, MARKERS, 20))
    print(f"[L2 ] m[]: {[hex(x) for x in m]}")
    if m[4] & 1 == 1:
        blk = read_mem(d, DRAM, 512)
        print(f"[L2 ] read block 0 first 16: {blk[:16].hex()}  last 2B: {blk[-2:].hex()}")
        print(f"[L2 ] boot sector signature {'OK' if blk[-2:] == b'\\x55\\xaa' else 'MISSING'}")

    print("\n[done] Two-call pipeline test complete.")


if __name__ == "__main__":
    main()
