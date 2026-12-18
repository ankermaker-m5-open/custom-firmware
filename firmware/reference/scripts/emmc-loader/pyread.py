#!/usr/bin/env python3
"""Read one eMMC region (start_LBA, nblocks) per SPL launch.

The Ingenic ROM allows exactly ONE PROGRAM_START1 per power-cycle, so this reads
a single partition-sized span into DRAM in one launch, then drains it over USB.

Usage (inside m5dev box), after a fresh power-cycle into download mode:
  python3 pyread.py <start_lba> <nblocks> <outfile>
  python3 pyread.py --part <name>        # use the built-in GPT table below

The span must fit in the 128 MB DRAM window (<= 262144 blocks).
"""
import sys, time, struct, os
import usb.core, usb.util

VID, PID = 0xa108, 0xeaef
OUT, IN = 0x40, 0xC0
VR_SET_DATA_ADDRESS, VR_SET_DATA_LENGTH, VR_PROGRAM_START1, VR_GET_CPU_INFO = 1, 2, 4, 0
EP_OUT, EP_IN = 0x01, 0x81

SPL  = os.environ.get("M5_SPL_BIN", os.path.expanduser("~/tools/ingenic-usbboot/spl.bin"))
LOAD, EXEC = 0xb2401000, 0xb2401800
CTL_ADDR = 0xb2401420            # STAGE word; +4 = start LBA; +8 = nblocks
STATUS_ADDR = 0xb2401410
MARKERS = 0xb2401430             # m[0..4]
JMARK   = 0xb2401450             # j[0..4]
M4_ADDR = MARKERS + 16
DRAM = 0xa0000000
RUNNING = 0x11110000
STAGE = 12
MAX_BLOCKS = 262144              # 128 MiB DRAM window
OUTDIR = os.environ.get("M5_OUT_DIR", os.path.expanduser("~/dtout"))

# GPT partitions (from the parsed table); name -> (start_lba, nblocks)
PARTS = {
    "kernel":   (2048,    16384),
    "rootfs":   (18432,   131072),
    "kernel2":  (149504,  16384),
    "rootfs2":  (165888,  131072),
    "ota":      (296960,  2048),
    "backup":   (299008,  8192),
    "config":   (307200,  16384),
    "reserve1": (323584,  16384),
    "reserve2": (339968,  32768),
    "reserve3": (372736,  65536),
}


def vout(d, req, val, to=2000):
    d.ctrl_transfer(OUT, req, (val >> 16) & 0xffff, val & 0xffff, None, to)


def bulk_out(d, data, to=20000):
    n = d.write(EP_OUT, data, to)
    if n != len(data):
        sys.exit(f"bulk-out short {n}/{len(data)}")


def read_mem(d, addr, length, to=30000, cto=2000):
    vout(d, VR_SET_DATA_ADDRESS, addr, cto)
    vout(d, VR_SET_DATA_LENGTH, length, cto)
    return bytes(d.read(EP_IN, length, to))


def read_dram(d, addr, length, sub=256 * 1024, retries=3):
    out = bytearray(); off = 0
    while off < length:
        n = min(sub, length - off)
        for attempt in range(retries):
            try:
                out += read_mem(d, addr + off, n, to=20000, cto=2000); break
            except Exception as e:
                if attempt == retries - 1:
                    raise IOError(f"DRAM read failed at +{off} ({n}B): {e!r}")
        off += n
        sys.stdout.write(f"\r  draining DRAM {off//1024}/{length//1024} KiB   ")
        sys.stdout.flush()
    print()
    return bytes(out)


def main():
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == "--part":
        name = a[1]
        if name not in PARTS:
            sys.exit(f"unknown part {name}; have {list(PARTS)}")
        start, nblk = PARTS[name]
        out = os.path.join(OUTDIR, f"{name}.img")
    elif len(a) >= 3:
        start, nblk, out = int(a[0], 0), int(a[1], 0), a[2]
        name = os.path.basename(out)
    else:
        sys.exit(__doc__)
    if nblk > MAX_BLOCKS:
        sys.exit(f"nblocks {nblk} > DRAM window {MAX_BLOCKS}")

    d = usb.core.find(idVendor=VID, idProduct=PID)
    if d is None:
        sys.exit("device a108:eaef not found -- power-cycle into download mode")
    try:
        ci = bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode("ascii", "replace")
    except Exception as e:
        sys.exit(f"GET_CPU_INFO failed (re-cycle): {e!r}")
    print(f"[dev] {ci} addr={d.address}  region '{name}' start_LBA={start} nblocks={nblk} "
          f"({nblk*512/2**20:.2f} MiB) -> {out}")

    spl = open(SPL, "rb").read()
    vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)
    vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR); vout(d, VR_SET_DATA_LENGTH, 4); bulk_out(d, struct.pack("<I", STAGE))
    vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR + 4); vout(d, VR_SET_DATA_LENGTH, 4); bulk_out(d, struct.pack("<I", start))
    vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR + 8); vout(d, VR_SET_DATA_LENGTH, 4); bulk_out(d, struct.pack("<I", nblk))
    print(f"[load] SPL {len(spl)} bytes, STAGE={STAGE}; launching...")

    vout(d, VR_PROGRAM_START1, EXEC)
    t0 = time.time(); returned = False
    # card init alone can take 100s; bursts add ~0.7s per 64 blocks @400kHz
    budget = int(os.environ.get("BUDGET", "0")) or max(300, int(nblk * 1.4 / 64) + 180)
    print(f"[run ] polling for SPL return (up to {budget}s for {nblk*512/2**20:.1f} MiB)...")
    # USB is blocked while SPL executes; poll lightly and wait for return
    while time.time() - t0 < budget:
        try:
            v = struct.unpack("<I", read_mem(d, STATUS_ADDR, 4, to=1500, cto=800))[0]
            if v != RUNNING:
                returned = True; break
        except Exception:
            pass
        time.sleep(2.0)
        if int(time.time() - t0) % 10 < 2:
            print(f"  [waiting] t={time.time()-t0:.0f}s / {budget}s")
    if not returned:
        sys.exit(f"[halt] SPL never returned within {budget}s -- power-cycle and retry")
    dt = time.time() - t0
    m = struct.unpack("<5I", read_mem(d, MARKERS, 20))
    j = struct.unpack("<5I", read_mem(d, JMARK, 20))
    ready = (m[1] & 0xff) == 1
    got = m[3]
    full = (m[4] & 0xffff0000) == 0x5A040000 and (m[4] & 1) == 1
    print(f"[diag] returned in {dt:.1f}s ready={ready} got={got}/{nblk} m4={m[4]:#010x} "
          f"j0(sec)={j[0]} j3(es:ns)={j[3]:#010x}")
    if not ready:
        sys.exit(f"[halt] card not ready (m1={m[1]:#010x}) -- power-cycle and retry")
    if got == 0:
        sys.exit(f"[halt] 0 blocks read (m4={m[4]:#010x}) -- read failed")
    data = read_dram(d, DRAM, got * 512)
    open(out, "wb").write(data)
    print(f"[done] wrote {len(data)} bytes to {out}  (full={full}, got {got}/{nblk} blocks)")


if __name__ == "__main__":
    main()
