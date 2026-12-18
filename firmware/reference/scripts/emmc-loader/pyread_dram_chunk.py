#!/usr/bin/env python3
"""One-shot SPL stage=12 launch that reads a chunk of eMMC into DRAM, drains
DRAM to outfile, then launches SPL stage=22 to WDT-reset the chip. Designed
to be invoked from pyread_dram.py once per chunk.

Poll pattern (matches pyread.py known-good):
  soc.c writes STATUS = 0x11110000 (RUNNING) BEFORE calling spl_dump_emmc,
  then STATUS = 0x600Dxxxx AFTER. Two-phase poll avoids the race where the
  host reads STATUS before SPL's 'st[0] = RUNNING' line executes.

On ANY failure the child still tries to fire stage=22 (WDT) so the device
re-enumerates and the parent can retry rather than needing a manual cycle.

Usage:
    pyread_dram_chunk.py <start_lba> <nblocks> <outfile> <file_offset>
"""
import sys, os, time, struct
import usb.core

VID, PID = 0xa108, 0xeaef
OUT, IN = 0x40, 0xC0
EP_OUT, EP_IN = 0x01, 0x81
VR_SET_DATA_ADDRESS, VR_SET_DATA_LENGTH, VR_PROGRAM_START1, VR_GET_CPU_INFO = 1, 2, 4, 0

SPL         = os.environ.get("M5_SPL_BIN", os.path.expanduser("~/tools/ingenic-usbboot/spl.bin"))
LOAD, EXEC  = 0xb2401000, 0xb2401800
CTL_ADDR    = 0xb2401420
STATUS_ADDR = 0xb2401410
MARKERS     = 0xb2401430
JMARK       = 0xb2401450
DRAM_BASE   = 0xa0000000
STAGE_READ      = 12
STAGE_WDT_RESET = 22
RUNNING         = 0x11110000
BULK_IN_CHUNK   = 8192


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
    outfile    = sys.argv[3]
    fileoff    = int(sys.argv[4], 0)
    if nblocks < 1:
        sys.exit("nblocks must be >= 1")

    d = usb.core.find(idVendor=VID, idProduct=PID)
    if d is None:
        sys.exit(2)
    try:
        bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode("ascii", "replace")
    except Exception as e:
        sys.exit(f"cpu_info failed: {e}")

    spl = open(SPL, "rb").read()
    vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)

    # CTL: stage, lba, nblocks
    for off, val in ((0, STAGE_READ), (4, start_lba), (8, nblocks)):
        write_word(d, CTL_ADDR + off, val)

    print(f"ADDR {d.address} start_lba={start_lba} nblocks={nblocks}", flush=True)
    t_launch = time.time()
    vout(d, VR_PROGRAM_START1, EXEC)

    # Phase 1: wait for SPL to write RUNNING (<= 5s normally; soc.c BSS clear
    # then `st[0] = 0x11110000`). If we never see RUNNING we assume we raced
    # past it and skip to phase 2.
    saw_running = False
    t_p1 = time.time()
    while time.time() - t_p1 < 5.0:
        try:
            v = struct.unpack("<I", read_mem(d, STATUS_ADDR, 4, to=1500, cto=800))[0]
            if v == RUNNING:
                saw_running = True
                break
            # If we already see 0x600D before seeing RUNNING, SPL finished
            # super fast (unlikely for CMD18) -- fall through to phase 2.
            if (v & 0xffff0000) == 0x600D0000:
                break
        except Exception:
            pass
        time.sleep(0.3)

    # Phase 2: wait for STATUS != RUNNING. SPL is CPU-bound in CMD18 loop;
    # ROM USB mediator is dormant -> ctrl_transfer times out. On completion
    # ROM resumes USB and we read 0x600Dxxxx.
    budget_s = max(60, nblocks // 100 + 30)
    returned = False
    last_v = None
    t_p2 = time.time()
    while time.time() - t_p2 < budget_s:
        try:
            v = struct.unpack("<I", read_mem(d, STATUS_ADDR, 4, to=1500, cto=800))[0]
            last_v = v
            if v != RUNNING:
                returned = True
                break
        except Exception:
            pass
        time.sleep(2.0)
    dt_spl = time.time() - t_launch
    if not returned:
        fire_wdt_reset(d)
        sys.exit(f"SPL never returned within {budget_s}s (saw_running={saw_running})")

    # Confirm with a MARKERS read (retry a few times -- ROM may still be
    # waking up right after SPL returns).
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

    ok = (m[4] & 0xffff0000) == 0x5A040000 and (m[4] & 1) == 1
    got = m[3]
    if not ok or got != nblocks:
        fire_wdt_reset(d)
        sys.exit(f"read incomplete: m4={m[4]:#010x} got={got}/{nblocks} "
                 f"m1={m[1]:#010x} j3(es:ns)={j[3]:#010x}")

    chunk_bytes = nblocks * 512
    buf = bytearray()
    off = 0
    short_streak = 0
    t_drain = time.time()
    while off < chunk_bytes:
        n = min(BULK_IN_CHUNK, chunk_bytes - off)
        try:
            got_b = read_mem(d, DRAM_BASE + off, n, to=8000, cto=2000)
        except Exception as e:
            fire_wdt_reset(d)
            sys.exit(f"DRAM drain failed at +{off}: {e}")
        buf += got_b
        if len(got_b) < n:
            short_streak += 1
            if short_streak > 16:
                fire_wdt_reset(d)
                sys.exit(f"drain stalled: got {len(buf)}/{chunk_bytes}")
        else:
            short_streak = 0
        off += len(got_b)
    if len(buf) != chunk_bytes:
        fire_wdt_reset(d)
        sys.exit(f"drain size wrong: {len(buf)}/{chunk_bytes}")

    if os.path.exists(outfile):
        f = open(outfile, "r+b")
    else:
        f = open(outfile, "wb")
    f.seek(fileoff)
    f.write(bytes(buf))
    f.flush(); os.fsync(f.fileno())
    f.close()

    print(f"OK lba={start_lba} nblk={nblocks} bytes={len(buf)} "
          f"spl_dt={dt_spl:.2f}s drain_dt={time.time()-t_drain:.2f}s "
          f"m4={m[4]:#010x}", flush=True)

    fire_wdt_reset(d)


if __name__ == "__main__":
    main()
