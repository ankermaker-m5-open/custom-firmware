#!/usr/bin/env python3
"""Read the eMMC's JEDEC boot partition 1 or 2 (CMD6 PARTITION_ACCESS switch)
via our SPL. Stage=20 selects boot1, stage=21 selects boot2.

Usage:
    pyread_boot.py <1|2> <nblocks> <outfile>
"""
import sys, time, struct, os
import usb.core

VID, PID = 0xa108, 0xeaef
OUT, IN = 0x40, 0xC0
VR_SET_DATA_ADDRESS, VR_SET_DATA_LENGTH, VR_PROGRAM_START1, VR_GET_CPU_INFO = 1, 2, 4, 0
EP_OUT, EP_IN = 0x01, 0x81
import os; SPL = os.environ.get("M5_SPL_BIN", os.path.expanduser("~/tools/ingenic-usbboot/spl.bin"))
LOAD, EXEC = 0xb2401000, 0xb2401800
CTL_ADDR = 0xb2401420
STATUS_ADDR = 0xb2401410
MARKERS = 0xb2401430
JMARK   = 0xb2401450
DRAM = 0xa0000000
RUNNING = 0x11110000


def vout(d, req, val, to=2000):
    d.ctrl_transfer(OUT, req, (val >> 16) & 0xffff, val & 0xffff, None, to)

def bulk_out(d, data, to=20000):
    n = d.write(EP_OUT, data, to)
    if n != len(data): sys.exit(f"bulk-out short {n}/{len(data)}")

def read_mem(d, addr, length, to=30000):
    vout(d, VR_SET_DATA_ADDRESS, addr); vout(d, VR_SET_DATA_LENGTH, length)
    return bytes(d.read(EP_IN, length, to))


def main():
    if len(sys.argv) != 4: sys.exit(__doc__)
    part = int(sys.argv[1])
    nblk = int(sys.argv[2], 0)
    outf = sys.argv[3]
    if part not in (1, 2): sys.exit("partition must be 1 or 2")
    stage = 20 if part == 1 else 21

    d = usb.core.find(idVendor=VID, idProduct=PID)
    if d is None: sys.exit("device not found")
    ci = bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode()
    print(f"[dev] {ci}  reading boot{part} ({nblk} blocks)")

    spl = open(SPL, "rb").read()
    vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)
    for off, val in ((0, stage), (4, 0), (8, nblk)):
        vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR + off); vout(d, VR_SET_DATA_LENGTH, 4)
        bulk_out(d, struct.pack("<I", val))
    vout(d, VR_PROGRAM_START1, EXEC)

    t0 = time.time()
    budget = max(120, int(nblk * 1.4 / 64) + 30)
    while time.time() - t0 < budget:
        try:
            v = struct.unpack("<I", read_mem(d, STATUS_ADDR, 4, to=1500))[0]
            if v != RUNNING: break
        except Exception:
            pass
        time.sleep(1.0)
        print(f"  [waiting] t={time.time()-t0:.0f}/{budget}")
    else:
        sys.exit("[halt] SPL never returned")

    m = struct.unpack("<5I", read_mem(d, MARKERS, 20))
    j = struct.unpack("<5I", read_mem(d, JMARK, 20))
    print(f"[diag] m={[hex(x) for x in m]}")
    print(f"       j={[hex(x) for x in j]}")
    if not ((m[4] & 0xffff0000) == 0x5A040000 and (m[4] & 1)):
        print(f"[warn] read not full-success (m4={m[4]:#x} m3={m[3]})")

    got = m[3]
    data = bytearray()
    off = 0
    while off < got * 512:
        n = min(256 * 1024, got * 512 - off)
        data += read_mem(d, DRAM + off, n)
        off += n
        sys.stdout.write(f"\r  drain {off//1024}/{got*512//1024} KiB "); sys.stdout.flush()
    print()
    open(outf, "wb").write(bytes(data))
    print(f"[done] wrote {len(data)} bytes to {outf}")


if __name__ == "__main__":
    main()
