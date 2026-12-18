#!/usr/bin/env python3
"""Write one eMMC region (start_LBA, nblocks) per SPL launch.

The Ingenic ROM allows exactly ONE PROGRAM_START1 per power-cycle, so this
uploads the payload to DRAM at 0xa0000000, sets the control words at
0xb2401420+, arms the write path with magic 0xA54E4B52 at 0xb240142c, then
launches SPL. SPL issues CMD25 multi-block write to the specified LBA and
drains payload out of DRAM into eMMC.

Usage (inside m5dev box), after a fresh power-cycle into download mode:
  python3 pywrite.py <start_lba> <nblocks> <infile>
  python3 pywrite.py --part <name>                 # uses PARTS below

Safety: the span must fit in DRAM (<= 262144 blocks = 128 MiB). Writes to
the GPT/MBR region (LBA 0-33) are REFUSED here by default; override with
ALLOW_GPT=1 env var. No other LBA ranges are blocked -- the host script is
the only sanity gate, so double-check the args.
"""
import sys, time, struct, os, hashlib
import usb.core, usb.util

VID, PID = 0xa108, 0xeaef
OUT, IN = 0x40, 0xC0
VR_SET_DATA_ADDRESS, VR_SET_DATA_LENGTH, VR_PROGRAM_START1, VR_GET_CPU_INFO = 1, 2, 4, 0
EP_OUT, EP_IN = 0x01, 0x81

import os; SPL = os.environ.get("M5_SPL_BIN", os.path.expanduser("~/tools/ingenic-usbboot/spl.bin"))
LOAD, EXEC = 0xb2401000, 0xb2401800
# ctl region: 0xb2401410 STATUS, 0xb2401418 SRC_ADDR, 0xb2401420 stage,
#             0xb2401424 start_lba, 0xb2401428 nblocks, 0xb240142c arm_magic
STATUS_ADDR = 0xb2401410
SRC_ADDR    = 0xb2401418           # source address the SPL reads payload from
CTL_ADDR    = 0xb2401420           # +0 stage, +4 start_lba, +8 nblocks, +c arm
MARKERS = 0xb2401430               # m[0..4]
JMARK   = 0xb2401450               # j[0..4]
# DRAM payload parking spot: 16 MiB into DRAM, way above the SPL's own
# 0xDEADBEEF fill at 0xa0000000..0xa0000200 and the GPIO snapshot at
# 0xa0010000..0xa00100C0.
DRAM_PAYLOAD = 0xa0100000
# TCM area above the SPL. SPL ends ~0xb2403400; 0xb2404000 is clear.
TCM_PAYLOAD = 0xb2404000
TCM_PAYLOAD_MAX = 0xb2408000 - TCM_PAYLOAD   # 16 KiB headroom inside TCM
# Max bulk-out size the Ingenic ROM accepts per VR_SET_DATA_LENGTH when
# writing into DRAM. 128 KiB truncates to 1 KiB; 2 KiB works. Stay under.
BULK_OUT_CHUNK = 2048
RUNNING = 0x11110000
# L1 stage: 1 does the minimum (sdram_init, CPM ungate MSC) then returns.
# stage=12 (full init + eMMC read) leaves the DDR controller in a state
# where subsequent host USB-to-DRAM writes get corrupted (every other 2
# bytes zeroed). Verified empirically: stage=1 L1 + 4KB upload @ 0xa0000000
# matches bit-for-bit; stage=12 L1 + any-sized DRAM upload corrupts.
STAGE_INIT  = 1
STAGE_WRITE = 13
ARM_MAGIC = 0xA54E4B52
MAX_BLOCKS = 262144                # 128 MiB DRAM window

# GPT partitions (name -> (start_lba, nblocks))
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


def upload_block(d, addr, data, sub=BULK_OUT_CHUNK, label="RAM"):
    """Upload payload to `addr` in sub-sized chunks. The Ingenic ROM truncates
    large bulk-out writes to DRAM (seen: 128 KiB request -> 1 KiB transferred),
    so chunk small."""
    off = 0
    while off < len(data):
        n = min(sub, len(data) - off)
        vout(d, VR_SET_DATA_ADDRESS, addr + off)
        vout(d, VR_SET_DATA_LENGTH, n)
        bulk_out(d, data[off:off+n])
        off += n
        if (off & 0xffff) == 0 or off == len(data):
            sys.stdout.write(f"\r  uploading {label} {off//1024}/{len(data)//1024} KiB   ")
            sys.stdout.flush()
    print()


def verify_block(d, addr, data, sub=BULK_OUT_CHUNK, label="RAM"):
    """Readback and compare."""
    off = 0
    while off < len(data):
        n = min(sub, len(data) - off)
        got = read_mem(d, addr + off, n, to=20000, cto=2000)
        if got != data[off:off+n]:
            for i, (a, b) in enumerate(zip(got, data[off:off+n])):
                if a != b:
                    sys.exit(f"{label} readback mismatch at offset {off+i}: "
                             f"wrote {b:#04x} read {a:#04x}")
            sys.exit(f"{label} readback length mismatch at chunk @+{off}")
        off += n
        if (off & 0xffff) == 0 or off == len(data):
            sys.stdout.write(f"\r  verifying {label} {off//1024}/{len(data)//1024} KiB   ")
            sys.stdout.flush()
    print()


def main():
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == "--part":
        name = a[1]
        if name not in PARTS:
            sys.exit(f"unknown part {name}; have {list(PARTS)}")
        start_lba, part_blocks = PARTS[name]
        if len(a) < 3:
            sys.exit("--part <name> <infile>  (writes infile into the start of the partition)")
        infile = a[2]
    elif len(a) >= 3:
        start_lba, part_blocks = int(a[0], 0), None
        infile = a[2]
        _ = int(a[1], 0)  # nblocks hint; actual count from infile size
    else:
        sys.exit(__doc__)

    payload = open(infile, "rb").read()
    if len(payload) % 512:
        sys.exit(f"payload size {len(payload)} is not a multiple of 512")
    nblocks = len(payload) // 512
    if nblocks == 0:
        sys.exit("payload is empty")
    if nblocks > MAX_BLOCKS:
        sys.exit(f"nblocks {nblocks} > DRAM window {MAX_BLOCKS}")
    if part_blocks is not None and nblocks > part_blocks:
        sys.exit(f"payload {nblocks} blocks > partition size {part_blocks} blocks")

    # GPT safety: refuse LBA 0..33 unless explicitly overridden
    if start_lba < 34 and os.environ.get("ALLOW_GPT") != "1":
        sys.exit(f"refusing to write LBA {start_lba} (GPT range). Set ALLOW_GPT=1 to override.")

    sha = hashlib.sha256(payload).hexdigest()
    print(f"[info] payload: {infile} size={len(payload)} nblocks={nblocks} sha256={sha}")
    print(f"[info] target:  LBA {start_lba} .. {start_lba+nblocks-1}  "
          f"({nblocks*512/2**20:.3f} MiB)")

    d = usb.core.find(idVendor=VID, idProduct=PID)
    if d is None:
        sys.exit("device a108:eaef not found -- power-cycle into download mode")
    try:
        ci = bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode("ascii", "replace")
    except Exception as e:
        sys.exit(f"GET_CPU_INFO failed (re-cycle): {e!r}")
    print(f"[dev] {ci} addr={d.address}")

    # Decide source address: TCM for small writes (fast, no DRAM dependency),
    # DRAM for larger ones via a two-launch flow (L1 inits DRAM, host uploads,
    # L2 writes). The ROM's USB mediator is NOT serviced during SPL execution,
    # so a handshake inside SPL can't work — but the ROM DOES accept multiple
    # PROGRAM_START1 per power-cycle and USB works between launches.
    use_tcm = (len(payload) <= TCM_PAYLOAD_MAX)
    src = TCM_PAYLOAD if use_tcm else DRAM_PAYLOAD

    spl = open(SPL, "rb").read()

    if not use_tcm:
        # --- Launch 1: SPL with STAGE=1 does sdram_init + CPM ungate + returns.
        # stage=12 (full MMC init + read) leaves DDR in a state where
        # subsequent host-side USB-to-DRAM writes corrupt the payload. L2's
        # stage=13 will do its OWN full MMC init.
        vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)
        for off, val in ((0, STAGE_INIT), (4, 0), (8, 0), (0xc, 0)):
            vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR + off); vout(d, VR_SET_DATA_LENGTH, 4)
            bulk_out(d, struct.pack("<I", val))
        print(f"[L1  ] SPL {len(spl)} B uploaded, STAGE={STAGE_INIT} (sdram_init only); launching")
        vout(d, VR_PROGRAM_START1, EXEC)
        t0 = time.time(); l1_done = False
        while time.time() - t0 < 30:
            try:
                v = struct.unpack("<I", read_mem(d, STATUS_ADDR, 4, to=1500, cto=800))[0]
                if v != RUNNING:
                    l1_done = True; break
            except Exception:
                pass
            time.sleep(0.3)
        if not l1_done:
            sys.exit(f"[halt] L1 (STAGE={STAGE_INIT}) never returned in 30s")
        print(f"[L1  ] returned in {time.time()-t0:.2f}s — DRAM is up, MSC inited")

        # --- Upload payload to DRAM (TCM-upload-only path on L1 did NOT touch
        # this region, and stage=1 doesn't do the 0xDEADBEEF fill at
        # 0xa0000000..0xa0000200 — we're well above that at 0xa0100000). ---
        upload_block(d, DRAM_PAYLOAD, payload, label="DRAM")
        # NOTE: we deliberately skip read-back verify here. Each USB op after
        # the last SPL launch counts against the ROM's budget before it wedges.
        # If you want verify, add it back, but budget your writes accordingly.
    else:
        # TCM path: upload payload before launch (no DRAM init needed).
        vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)
        print(f"[load] SPL {len(spl)} bytes")
        upload_block(d, src, payload, label="TCM")
        verify_block(d, src, payload, label="TCM")

    # --- Launch write: set src addr, stage, start_lba, nblocks, arm_magic ---
    if not use_tcm:
        # DO NOT re-upload SPL (it's already in TCM from L1 — re-uploading would
        # clobber control-word addresses that overlap the SPL binary's offset
        # range). Instead just set the skip-sdram flag and the ctl words.
        vout(d, VR_SET_DATA_ADDRESS, 0xb2401414); vout(d, VR_SET_DATA_LENGTH, 4)
        bulk_out(d, struct.pack("<I", 0xDEADF00D))
    vout(d, VR_SET_DATA_ADDRESS, SRC_ADDR); vout(d, VR_SET_DATA_LENGTH, 4)
    bulk_out(d, struct.pack("<I", src))
    for off, val in ((0, STAGE_WRITE), (4, start_lba), (8, nblocks), (0xc, ARM_MAGIC)):
        vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR + off); vout(d, VR_SET_DATA_LENGTH, 4)
        bulk_out(d, struct.pack("<I", val))
    print(f"[ctl ] STAGE={STAGE_WRITE} src={src:#010x} start_lba={start_lba} "
          f"nblocks={nblocks} arm={ARM_MAGIC:#010x}  path={'TCM' if use_tcm else '2-launch DRAM'}")

    vout(d, VR_PROGRAM_START1, EXEC)
    t0 = time.time(); returned = False
    budget = int(os.environ.get("BUDGET", "0")) or max(300, int(nblocks * 1.4 / 64) + 180)
    print(f"[run ] polling for SPL return (up to {budget}s for {nblocks*512/2**20:.3f} MiB)...")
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
    put = m[3]
    full = (m[4] & 0xffff0000) == 0x5B040000 and (m[4] & 1) == 1
    print(f"[diag] returned in {dt:.1f}s ready={ready} put={put}/{nblocks} "
          f"m0={m[0]:#010x} m4={m[4]:#010x} j3(es:ns)={j[3]:#010x}")
    if not ready:
        sys.exit(f"[halt] card not ready (m1={m[1]:#010x}) -- power-cycle and retry")
    if m[0] & 0xff000000 != 0x5B000000:
        sys.exit(f"[halt] write path not entered (m0={m[0]:#010x}); "
                 "did the arm magic go through?  did we take the read branch?")
    if put == 0:
        sys.exit(f"[halt] 0 blocks written (m4={m[4]:#010x})")
    if put != nblocks:
        sys.exit(f"[halt] partial write: {put}/{nblocks} blocks "
                 f"(j3=es:ns={j[3]:#010x}) -- redo this span after next power-cycle")
    print(f"[done] wrote {put} blocks ({put*512} bytes) to LBA {start_lba}  (full={full})")


if __name__ == "__main__":
    main()
