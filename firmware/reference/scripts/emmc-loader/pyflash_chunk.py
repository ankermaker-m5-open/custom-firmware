#!/usr/bin/env python3
"""One-shot SPL launch to write a single <= 16 KiB chunk to eMMC, with
auto-reset (WDT) at the end. Designed to be invoked from pyflash.py once
per chunk — each invocation gets a fresh libusb context so the stale
device-list issue after WDT reset doesn't bite us.

Usage:
    pyflash_chunk.py <start_lba> <chunk_bytes_hex>  OR
    pyflash_chunk.py <start_lba> --infile <path> --offset <byte_off> --len <byte_len>

Exits 0 on successful launch (SPL was told to go). The caller is
responsible for waiting for USB re-enumeration before invoking us again.
"""
import sys, os, time, struct, argparse
import usb.core

VID, PID = 0xa108, 0xeaef
OUT, IN = 0x40, 0xC0
EP_OUT, EP_IN = 0x01, 0x81
VR_SET_DATA_ADDRESS, VR_SET_DATA_LENGTH, VR_PROGRAM_START1, VR_GET_CPU_INFO = 1, 2, 4, 0

SPL         = os.environ.get("M5_SPL_BIN", os.path.expanduser("~/tools/ingenic-usbboot/spl.bin"))
LOAD, EXEC  = 0xb2401000, 0xb2401800
SRC_ADDR    = 0xb2401418
CTL_ADDR    = 0xb2401420
TCM_PAYLOAD = 0xb2404000
ARM_MAGIC   = 0xA54E4B52
STAGE_WRITE_FULL = 13
AUTO_RESET_ADDR  = 0xb240141c
AUTO_RESET_MAGIC = 0x0DEAD0DE
BULK_CHUNK  = 2048


def vout(d, req, val, to=2000):
    d.ctrl_transfer(OUT, req, (val >> 16) & 0xffff, val & 0xffff, None, to)

def bulk_out(d, data, to=15000):
    n = d.write(EP_OUT, data, to)
    if n != len(data):
        raise IOError(f"bulk-out short {n}/{len(data)}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("start_lba", type=lambda s: int(s, 0))
    ap.add_argument("--infile", required=True)
    ap.add_argument("--offset", type=int, required=True)
    ap.add_argument("--len",    type=int, required=True)
    args = ap.parse_args()

    with open(args.infile, "rb") as f:
        f.seek(args.offset)
        payload = f.read(args.len)
    if len(payload) % 512:
        payload += b"\x00" * (512 - len(payload) % 512)
    nblocks = len(payload) // 512

    d = usb.core.find(idVendor=VID, idProduct=PID)
    if d is None:
        sys.exit(2)
    # sanity
    try:
        bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode("ascii", "replace")
    except Exception as e:
        sys.exit(f"cpu_info failed: {e}")

    # Upload SPL (persists in TCM across resets, but cheap insurance)
    spl = open(SPL, "rb").read()
    vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)

    # Upload payload to TCM in 2 KiB chunks
    off = 0
    while off < len(payload):
        n = min(BULK_CHUNK, len(payload) - off)
        vout(d, VR_SET_DATA_ADDRESS, TCM_PAYLOAD + off)
        vout(d, VR_SET_DATA_LENGTH, n)
        bulk_out(d, payload[off:off+n])
        off += n

    # src addr
    vout(d, VR_SET_DATA_ADDRESS, SRC_ADDR); vout(d, VR_SET_DATA_LENGTH, 4)
    bulk_out(d, struct.pack("<I", TCM_PAYLOAD))
    # auto-reset magic
    vout(d, VR_SET_DATA_ADDRESS, AUTO_RESET_ADDR); vout(d, VR_SET_DATA_LENGTH, 4)
    bulk_out(d, struct.pack("<I", AUTO_RESET_MAGIC))
    # ctl stage/lba/nblk/arm
    for off, val in ((0, STAGE_WRITE_FULL), (4, args.start_lba), (8, nblocks), (0xc, ARM_MAGIC)):
        vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR + off); vout(d, VR_SET_DATA_LENGTH, 4)
        bulk_out(d, struct.pack("<I", val))
    # Report address so parent can wait for a different one
    print(f"ADDR {d.address}", flush=True)
    # launch
    vout(d, VR_PROGRAM_START1, EXEC)
    # SPL writes + fires WDT. We exit.


if __name__ == "__main__":
    main()
