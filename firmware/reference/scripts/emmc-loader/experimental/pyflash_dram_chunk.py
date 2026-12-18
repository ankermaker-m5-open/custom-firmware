#!/usr/bin/env python3
"""One-shot SPL-stage=13 write of a chunk of eMMC from DRAM, with the
two-launch dance required so sdram_init doesn't scrub our uploaded payload.

Per §6b: sdram_init runs with every SPL launch and scrambles DRAM with its
training patterns (0xAAAA.., 0x5555..). Plus, spl_dump_emmc unconditionally
writes 0xDEADBEEF to DRAM[0..127] near the top. Both have to be avoided:

  1. Upload SPL
  2. Launch stage=1 (sdram_init + early return). DRAM now initialized.
  3. Set 0xb2401414 = 0xDEADF00D so the next launch SKIPS sdram_init
     (soc.c reads this and self-clears). Do NOT re-upload SPL between
     launches — the SPL image spans 0xb2401414 and would clobber it.
  4. Upload payload to DRAM at 0xa0000200 (offset +512) so the DEADBEEF
     clobber at 0xa0000000..0x0xa00001FF doesn't touch our payload.
  5. Set CTL: stage=13, lba, nblocks, _src=0xa0000200, arm-magic.
  6. Launch stage=13 -> SPL does CMD25 multi-block write from DRAM.
  7. Verify m[4] = 0x5B040001.
  8. Fire stage=22 WDT so parent can see re-enum.

On ANY failure the child still tries to fire stage=22 (WDT) so the device
re-enumerates and the parent can retry rather than needing a manual cycle.

Usage:
    pyflash_dram_chunk.py <start_lba> <nblocks> <infile> <file_offset>
"""
import sys, os, time, struct
import usb.core

VID, PID = 0xa108, 0xeaef
OUT, IN = 0x40, 0xC0
EP_OUT, EP_IN = 0x01, 0x81
VR_SET_DATA_ADDRESS, VR_SET_DATA_LENGTH, VR_PROGRAM_START1, VR_GET_CPU_INFO = 1, 2, 4, 0

SPL         = os.environ.get("M5_SPL_BIN", os.path.expanduser("~/tools/ingenic-usbboot/spl.bin"))
LOAD, EXEC  = 0xb2401000, 0xb2401800
SRC_ADDR    = 0xb2401418   # ctl: SPL reads data from here
SKIP_ADDR   = 0xb2401414   # soc.c: 0xDEADF00D here -> skip sdram_init
STATUS_ADDR = 0xb2401410
CTL_ADDR    = 0xb2401420   # +0 stage; +4 lba; +8 nblocks
ARM_ADDR    = 0xb240142c   # arm-magic required by stage=13 and =15
MARKERS     = 0xb2401430
JMARK       = 0xb2401450
DRAM_BASE   = 0xa0000000
DRAM_PAYLOAD = 0xa0000200  # +512 to dodge SPL's DEADBEEF clobber at [0..511]
STAGE_SDRAM_ONLY = 1       # sdram_init + CPM ungate + early return
STAGE_WRITE     = 13
STAGE_WDT_RESET = 22
ARM_MAGIC       = 0xA54E4B52
RUNNING         = 0x11110000
SKIP_SDRAM_MAGIC = 0xDEADF00D
BULK_OUT_CHUNK  = 16384    # safe per-transfer upload size


def vout(d, req, val, to=2000):
    d.ctrl_transfer(OUT, req, (val >> 16) & 0xffff, val & 0xffff, None, to)

def bulk_out(d, data, to=15000):
    n = d.write(EP_OUT, data, to)
    if n != len(data):
        raise IOError(f"bulk-out short {n}/{len(data)}")

def write_word(d, addr, val):
    vout(d, VR_SET_DATA_ADDRESS, addr)
    vout(d, VR_SET_DATA_LENGTH, 4)
    bulk_out(d, struct.pack("<I", val))

def read_mem(d, addr, length, to=20000, cto=800):
    vout(d, VR_SET_DATA_ADDRESS, addr, cto)
    vout(d, VR_SET_DATA_LENGTH, length, cto)
    return bytes(d.read(EP_IN, length, to))


def fire_wdt_reset(d):
    """Best-effort: upload stage=22 trigger. Device will WDT-reset shortly."""
    try:
        write_word(d, CTL_ADDR, STAGE_WDT_RESET)
        try:
            vout(d, VR_PROGRAM_START1, EXEC)
        except Exception:
            pass
    except Exception:
        pass


def main():
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    start_lba  = int(sys.argv[1], 0)
    nblocks    = int(sys.argv[2], 0)
    infile     = sys.argv[3]
    fileoff    = int(sys.argv[4], 0)
    if nblocks < 1:
        sys.exit("nblocks must be >= 1")
    chunk_bytes = nblocks * 512

    with open(infile, "rb") as f:
        f.seek(fileoff)
        payload = f.read(chunk_bytes)
    if len(payload) != chunk_bytes:
        # tail-pad with zeros if we overran (last chunk of a non-aligned file)
        payload = payload + (b"\x00" * (chunk_bytes - len(payload)))

    d = usb.core.find(idVendor=VID, idProduct=PID)
    if d is None:
        sys.exit(2)
    try:
        bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode("ascii", "replace")
    except Exception as e:
        sys.exit(f"cpu_info failed: {e}")

    spl = open(SPL, "rb").read()
    vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)

    # ---------------- Launch 1: stage=1, sdram_init + early return ----------
    # Must do this first so DRAM is initialized before we upload payload.
    write_word(d, CTL_ADDR, STAGE_SDRAM_ONLY)
    print(f"ADDR {d.address} start_lba={start_lba} nblocks={nblocks} payload={len(payload)}B",
          flush=True)
    t_launch1 = time.time()
    vout(d, VR_PROGRAM_START1, EXEC)

    def wait_spl_return(budget_s, label):
        """Two-phase poll: wait for RUNNING, then wait for !=RUNNING."""
        saw_running = False
        t = time.time()
        while time.time() - t < 5.0:
            try:
                v = struct.unpack("<I", read_mem(d, STATUS_ADDR, 4, to=1500, cto=800))[0]
                if v == RUNNING: saw_running = True; break
                if (v & 0xffff0000) == 0x600D0000: break
            except Exception: pass
            time.sleep(0.3)
        t = time.time()
        while time.time() - t < budget_s:
            try:
                v = struct.unpack("<I", read_mem(d, STATUS_ADDR, 4, to=1500, cto=800))[0]
                if v != RUNNING: return True, saw_running, v
            except Exception: pass
            time.sleep(2.0)
        return False, saw_running, None

    ok, _sr, _v = wait_spl_return(45, "stage=1")
    dt_l1 = time.time() - t_launch1
    if not ok:
        fire_wdt_reset(d)
        sys.exit(f"stage=1 (sdram_init) never returned within 45s")

    # ---------------- Prep for Launch 2 ----------------
    # 1) Tell soc.c to skip sdram_init next launch (so our DRAM upload survives)
    write_word(d, SKIP_ADDR, SKIP_SDRAM_MAGIC)
    # 2) Upload payload to DRAM at +512 (dodge the DEADBEEF clobber in
    #    spl_dump_emmc which writes dst[0..127] = 0xDEADBEEF)
    off = 0
    while off < chunk_bytes:
        n = min(BULK_OUT_CHUNK, chunk_bytes - off)
        vout(d, VR_SET_DATA_ADDRESS, DRAM_PAYLOAD + off)
        vout(d, VR_SET_DATA_LENGTH, n)
        bulk_out(d, payload[off:off+n])
        off += n
    # 3) CTL: stage=13, lba, nblocks, _src = DRAM+512, arm-magic
    for addr, val in ((CTL_ADDR,     STAGE_WRITE),
                      (CTL_ADDR + 4, start_lba),
                      (CTL_ADDR + 8, nblocks),
                      (SRC_ADDR,     DRAM_PAYLOAD),
                      (ARM_ADDR,     ARM_MAGIC)):
        write_word(d, addr, val)

    # ---------------- Launch 2: stage=13, CMD25 multi-block write ----------
    t_launch2 = time.time()
    vout(d, VR_PROGRAM_START1, EXEC)
    budget_s = max(60, nblocks // 100 + 30)
    returned, saw_running, last_v = wait_spl_return(budget_s, "stage=13")
    dt_spl = time.time() - t_launch2
    if not returned:
        fire_wdt_reset(d)
        sys.exit(f"stage=13 SPL never returned within {budget_s}s "
                 f"(saw_running={saw_running})")

    # Read markers to confirm success. stage=13 writes m[4]=0x5B040001 on
    # full success; m[3] = blocks actually written.
    m = None
    for attempt in range(5):
        try:
            m = struct.unpack("<5I", read_mem(d, MARKERS, 20, to=5000, cto=2000))
            break
        except Exception as e:
            if attempt == 4:
                fire_wdt_reset(d)
                sys.exit(f"MARKERS read failed after retries: {e} (status={last_v:#010x})")
            time.sleep(0.5)

    try:
        j = struct.unpack("<5I", read_mem(d, JMARK, 20, to=5000, cto=2000))
    except Exception:
        j = (0,0,0,0,0)

    ok = (m[4] & 0xffff0000) == 0x5B040000 and (m[4] & 1) == 1
    put = m[3]
    if not ok or put != nblocks:
        fire_wdt_reset(d)
        sys.exit(f"write incomplete: m4={m[4]:#010x} put={put}/{nblocks} "
                 f"m1={m[1]:#010x} j3(es:ns)={j[3]:#010x}")

    print(f"OK lba={start_lba} nblk={nblocks} bytes={chunk_bytes} "
          f"l1_dt={dt_l1:.2f}s spl_dt={dt_spl:.2f}s m4={m[4]:#010x}", flush=True)

    fire_wdt_reset(d)


if __name__ == "__main__":
    main()
