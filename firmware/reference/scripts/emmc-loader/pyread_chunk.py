#!/usr/bin/env python3
"""One-shot SPL launch that reads a single <= 16 KiB chunk of eMMC into TCM,
drains TCM to disk, then triggers a WDT reset from the host. Designed to be
invoked from pyread_tcm.py once per chunk — each invocation gets a fresh
libusb context so the stale device-list issue after WDT reset doesn't bite.

Usage:
    pyread_chunk.py <start_lba> <nblocks> <outfile> <file_offset>

Appends bytes to outfile at file_offset. Exits 0 on success. Caller waits
for USB re-enumeration (via sysfs) before invoking us for the next chunk.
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
TCM_PAYLOAD = 0xb2404000             # SPL stage=14 writes read data here
AUTO_RESET_ADDR  = 0xb240141c
STAGE_READ_CHUNK = 14
STAGE_WDT_RESET  = 22
RUNNING          = 0x11110000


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

def read_mem(d, addr, length, to=5000):
    vout(d, VR_SET_DATA_ADDRESS, addr)
    vout(d, VR_SET_DATA_LENGTH, length)
    return bytes(d.read(EP_IN, length, to))


def main():
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    start_lba  = int(sys.argv[1], 0)
    nblocks    = int(sys.argv[2], 0)
    outfile    = sys.argv[3]
    fileoff    = int(sys.argv[4], 0)
    if nblocks < 1 or nblocks > 32:
        sys.exit(f"nblocks must be 1..32 (got {nblocks})")

    d = usb.core.find(idVendor=VID, idProduct=PID)
    if d is None:
        sys.exit(2)
    try:
        bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode("ascii", "replace")
    except Exception as e:
        sys.exit(f"cpu_info failed: {e}")

    # Upload SPL — TCM is cleared each ROM boot so this is required
    spl = open(SPL, "rb").read()
    vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)

    # Make sure NO auto-reset magic is armed — we need SPL to RETURN so we
    # can read TCM before firing WDT ourselves.
    write_word(d, AUTO_RESET_ADDR, 0)

    # CTL: stage=14, lba=start_lba, nblocks
    for off, val in ((0, STAGE_READ_CHUNK), (4, start_lba), (8, nblocks)):
        write_word(d, CTL_ADDR + off, val)

    # NOTE: we do NOT write RUNNING to STATUS_ADDR. SPL never touches that
    # address. The detection pattern (see pyread.py) is: while SPL is
    # CPU-bound the ROM USB mediator is dormant so ctrl_transfer times out
    # and the poll stays in its except-pass loop. When SPL returns, ROM
    # resumes USB service and the next read_mem succeeds — breaking the
    # poll — regardless of what STATUS_ADDR actually contains.

    # Report current USB address so parent knows what to watch for re-enum
    print(f"ADDR {d.address}", flush=True)

    # Launch
    vout(d, VR_PROGRAM_START1, EXEC)

    # Poll until SPL returns. While SPL is CPU-bound the ROM USB mediator is
    # unresponsive and our ctrl_transfer times out; wrap in try/except and
    # retry. When SPL returns, ROM resumes USB service and we see a reply.
    t0 = time.time(); returned = False
    budget = 20.0  # 16 KiB at 400 kHz ~ 3s; generous
    while time.time() - t0 < budget:
        try:
            v = struct.unpack("<I", read_mem(d, STATUS_ADDR, 4, to=800))[0]
            if v != RUNNING:
                returned = True; break
        except Exception:
            pass
        time.sleep(0.05)
    dt = time.time() - t0
    if not returned:
        sys.exit(f"SPL never returned within {budget}s")

    # Read markers for diagnostics
    m = struct.unpack("<5I", read_mem(d, MARKERS, 20))
    j = struct.unpack("<5I", read_mem(d, JMARK, 20))
    ok = (m[4] & 0xffff0000) == 0x5A040000 and (m[4] & 1) == 1
    got = m[3]
    if not ok or got != nblocks:
        print(f"[err] read incomplete: m4={m[4]:#010x} got={got}/{nblocks} "
              f"m1={m[1]:#010x} j3(es:ns)={j[3]:#010x}", file=sys.stderr)
        sys.exit(3)

    # Drain TCM payload area (chunk_bytes = nblocks * 512). Short USB reads
    # must retry from the point we actually reached, not advance by the
    # requested length (that silently drops bytes and later wedges the ROM).
    chunk_bytes = nblocks * 512
    buf = bytearray()
    CHUNK = 4096
    off = 0
    short_streak = 0
    while off < chunk_bytes:
        n = min(CHUNK, chunk_bytes - off)
        got = read_mem(d, TCM_PAYLOAD + off, n, to=5000)
        buf += got
        if len(got) < n:
            short_streak += 1
            if short_streak > 8:
                sys.exit(f"drain stalled: got {len(buf)}/{chunk_bytes} "
                         f"(short read at off={off}: {len(got)}/{n})")
        else:
            short_streak = 0
        off += len(got)
    if len(buf) != chunk_bytes:
        sys.exit(f"drain size wrong: {len(buf)}/{chunk_bytes}")

    # Write to output file at correct offset
    # Open with 'r+b' if file exists, else 'wb' to create
    if os.path.exists(outfile):
        f = open(outfile, "r+b")
    else:
        f = open(outfile, "wb")
    f.seek(fileoff)
    f.write(bytes(buf))
    f.flush()
    os.fsync(f.fileno())
    f.close()

    print(f"OK lba={start_lba} nblk={nblocks} bytes={len(buf)} dt={dt:.2f}s "
          f"m4={m[4]:#010x}", flush=True)

    # Re-arm: set CTL stage=22 and PROGRAM_START1. SPL falls into stage=22,
    # fires WDT, spins. CPU resets, device re-enumerates.
    write_word(d, CTL_ADDR, STAGE_WDT_RESET)
    try:
        vout(d, VR_PROGRAM_START1, EXEC)
    except Exception:
        pass  # SPL may trigger reset so fast the ack vanishes — that's fine


if __name__ == "__main__":
    main()
