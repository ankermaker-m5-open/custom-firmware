#!/usr/bin/env python3
"""Pure-pyusb Ingenic X2000 SPL loader + DRAM reader (bypasses usbboot, which
-7's on claim_interface on the Pi). Loads our dumper SPL, runs it, then reads
back the status marker and block0 that the SPL staged in DRAM.

Protocol (from usbboot.c): control OUT vendor reqs for addr/len/program-start,
bulk EP 0x01 (out) / 0x81 (in). Memory read = SET_DATA_ADDRESS + SET_DATA_LENGTH
+ bulk-in. SPL load = SET_DATA_ADDRESS(0xb2401000)+len+bulk-out+PROGRAM_START1.
Run as root: sudo python3 pydump.py
"""
import sys, time, struct, os
import usb.core, usb.util

STAGE = int(os.environ.get("STAGE", "5"))   # 1..5, how far the SPL runs
CTL_ADDR, MARKERS_SRAM = 0xb2401420, 0xb2401430

VID, PID = 0xa108, 0xeaef
OUT = 0x40                      # OUT|VENDOR|DEVICE
IN  = 0xC0                      # IN |VENDOR|DEVICE
VR_SET_DATA_ADDRESS, VR_SET_DATA_LENGTH, VR_PROGRAM_START1 = 1, 2, 4
VR_GET_CPU_INFO = 0
EP_OUT, EP_IN = 0x01, 0x81
SPL   = os.environ.get("M5_SPL_BIN", os.path.expanduser("~/tools/ingenic-usbboot/spl.bin"))
LOAD, EXEC = 0xb2401000, 0xb2401800
STATUS_ADDR, DRAM = 0xb2401410, 0xa0000000
OUTDIR = os.environ.get("M5_OUT_DIR", os.path.expanduser("~/dtout"))

d = usb.core.find(idVendor=VID, idProduct=PID)
if d is None:
    sys.exit("device a108:eaef not found")
print(f"found bus={d.bus} addr={d.address}")

# sanity: control IN works?
try:
    ci = bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000))
    print("GET_CPU_INFO:", ci.decode("ascii", "replace"))
except Exception as e:
    sys.exit(f"GET_CPU_INFO failed (bad entry, re-cycle): {e!r}")

def vout(req, val, to=2000):
    d.ctrl_transfer(OUT, req, (val >> 16) & 0xffff, val & 0xffff, None, to)

def bulk_out(data, to=15000):
    n = d.write(EP_OUT, data, to)
    if n != len(data):
        sys.exit(f"bulk-out short {n}/{len(data)}")

def read_mem(addr, length, to=15000, cto=2000):
    vout(VR_SET_DATA_ADDRESS, addr, cto)
    vout(VR_SET_DATA_LENGTH, length, cto)
    return bytes(d.read(EP_IN, length, to))

# --- load + run SPL ---
spl = open(SPL, "rb").read()
print(f"[load] SPL {len(spl)} bytes -> 0x{LOAD:08x}")
vout(VR_SET_DATA_ADDRESS, LOAD)
vout(VR_SET_DATA_LENGTH, len(spl))
print("[load] bulk-out SPL ...")
bulk_out(spl)
# stage control word into SRAM header spare, so the SPL knows how far to run
print(f"[ctl ] STAGE={STAGE} -> 0x{CTL_ADDR:08x}")
vout(VR_SET_DATA_ADDRESS, CTL_ADDR)
vout(VR_SET_DATA_LENGTH, 4)
bulk_out(struct.pack("<I", STAGE))
# tier-B test index (patch40): from ~/dtout/idx.txt, default 0xFF = catalog mode
try:
    _idx = int(open(os.path.join(OUTDIR, "idx.txt")).read().strip(), 0)
except Exception:
    _idx = 0xFF
print(f"[ctl ] IDX={_idx} (0x{_idx:x}) -> 0x{CTL_ADDR+4:08x}")
vout(VR_SET_DATA_ADDRESS, CTL_ADDR + 4)
vout(VR_SET_DATA_LENGTH, 4)
bulk_out(struct.pack("<I", _idx))
print(f"[run ] PROGRAM_START1 0x{EXEC:08x}")
vout(VR_PROGRAM_START1, EXEC)

# Poll the status marker with short control timeouts. jzmmc_init with an
# unresponsive card can take ~100s (CMD1 retry loop), so poll up to ~150s.
POLL_S = float(os.environ.get("POLL_S", "150"))
print(f"[run ] polling for SPL return (up to ~{POLL_S:.0f}s)...")
val = None
t0 = time.time()
while time.time() - t0 < POLL_S:
    try:
        st = read_mem(STATUS_ADDR, 4, to=600, cto=400)
        val = struct.unpack("<I", st)[0]
        if val != 0x11110000:
            print(f"[stat] ROM responsive at ~+{time.time()-t0:.1f}s, STATUS=0x{val:08x}")
            break
        val = None
    except Exception:
        pass
    time.sleep(0.2)
if val is None:
    print(f"[stat] ROM never responsive within {POLL_S:.0f}s -- true hang")
    sys.exit(3)
else:
    print(f"[stat] STATUS = 0x{val:08x}  (0x600D0008=read8 ok)")

# --- read SRAM progress markers (always readable once ROM is alive) ---
try:
    mk = read_mem(MARKERS_SRAM, 20)
    m = struct.unpack("<5I", mk)
    print("[mark] m0=0x%08x stage  m1=0x%08x probe  m2=0x%08x caps  m3=0x%08x PXPIN-preclk  m4=0x%08x PXPIN-clk" % m)
    for nm, val in (("m3 pre-clock", m[3]), ("m4 with-clock", m[4])):
        print("       %-13s MSC0 PD16-25 = 0b%s  (1=high; CMD/DAT should idle HIGH)" % (nm, format((val >> 16) & 0x3ff, "010b")))
except Exception as e:
    print(f"[mark] SRAM marker read failed: {e!r}")
try:
    jz = struct.unpack("<5I", read_mem(0xb2401450, 20))
    print("[jzmk] j0=0x%08x j1=0x%08x j2=0x%08x j3=0x%08x j4=0x%08x" % jz)
    print("        (STAGE5: j0=CLKGR0 bit20=OST-gate, j1/j2=OSTcnt before/after,"
          " j3=delta after timer_init, j4=multiple)")
except Exception as e:
    print(f"[jzmk] jz marker read failed: {e!r}")

# --- GPIO all-port snapshot from DRAM 0xa0010000 (pinmux discovery) ---
try:
    gb = read_mem(0xa0010000, 6 * 8 * 4)
    g = struct.unpack("<%dI" % (6 * 8), gb)
    names = "ABCDEF"
    print("[gpio] idle-state snapshot (eMMC CMD/DAT idle HIGH -> look for a HIGH cluster):")
    for p in range(6):
        pin, intr, mask, pat1, pat0, pu, pd, tag = g[p*8:p*8+8]
        dev = (~intr) & (~mask) & 0xffffffff
        his = []
        for b in range(32):
            if pin & (1 << b):
                if (dev >> b) & 1:
                    md = "f%d" % (((pat1 >> b) & 1) << 1 | ((pat0 >> b) & 1))
                else:
                    md = "io"
                his.append("P%s%d:%s" % (names[p], b, md))
        print("  PORT %s PIN=0x%08x PAT1=0x%08x PAT0=0x%08x PU=0x%08x PD=0x%08x" % (names[p], pin, pat1, pat0, pu, pd))
        print("         HIGH: " + (" ".join(his) if his else "(none)"))
except Exception as e:
    print("[gpio] snapshot read failed: %r" % e)

# --- read block0 from DRAM (only meaningful at STAGE 5) ---
try:
    b0 = read_mem(DRAM, 4096)
    open(f"{OUTDIR}/block0.bin", "wb").write(b0)
    print("[blk0] first 32:", b0[:32].hex())
    print("[blk0] MBR sig @510:", b0[510:512].hex(), "(want 55aa)")
    nz = sum(1 for x in b0 if x)
    print(f"[blk0] non-zero bytes: {nz}/4096")
except Exception as e:
    print(f"[blk0] block0 read FAILED: {e!r}")

print("=== pydump done ===")
