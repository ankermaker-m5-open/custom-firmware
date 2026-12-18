#!/usr/bin/env python3
"""Flash a large file to eMMC via many TCM-only SPL launches in one power-cycle.

Each launch writes up to TCM_CHUNK bytes (= 16 KiB = 32 blocks). We reuse the
already-loaded SPL in TCM across launches, and only re-upload the chunk payload
and ctl words. The ROM accepts repeated PROGRAM_START1 per power-cycle, so no
cycles are needed mid-flash — except when USB wedges, in which case we save
progress, prompt for a power-cycle, and resume.

Usage:
  python3 pyflash.py <start_lba> <infile> [--state <path>] [--verify]

State file (JSON) records the next chunk index to write. On resume, starts
from there. Delete the state file to start over.

Safety:
  * Refuses LBA 0..33 (GPT). Set ALLOW_GPT=1 to override.
  * Refuses to write past the file's blocks.
"""
import os, sys, time, struct, json, hashlib, argparse
import usb.core

VID, PID = 0xa108, 0xeaef
OUT, IN = 0x40, 0xC0
VR_SET_DATA_ADDRESS, VR_SET_DATA_LENGTH, VR_PROGRAM_START1, VR_GET_CPU_INFO = 1, 2, 4, 0
EP_OUT, EP_IN = 0x01, 0x81

SPL         = os.environ.get("M5_SPL_BIN", os.path.expanduser("~/tools/ingenic-usbboot/spl.bin"))
LOAD, EXEC  = 0xb2401000, 0xb2401800
SRC_ADDR    = 0xb2401418
CTL_ADDR    = 0xb2401420
STATUS_ADDR = 0xb2401410
MARKERS     = 0xb2401430
TCM_PAYLOAD = 0xb2404000
TCM_CHUNK   = 14 * 1024          # 14 KiB per launch = 28 blocks. 16 KiB
                                 # corrupts the trailing 2 KiB (last 4 blocks)
                                 # because the SPL ends up reading TCM bytes
                                 # 0x3800..0x3FFF (= 0xb2407800..0xb2407FFF),
                                 # which sits in the flaky upper-TCM region.
                                 # 28 blocks keeps us below 0xb2407000.
RUNNING     = 0x11110000
STAGE_WRITE_FULL = 13             # full init + CMD25 (only stage we use now)
STAGE_WRITE_FAST = 15             # (abandoned; kept for reference)
AUTO_RESET_ADDR  = 0xb240141c     # SPL reads this; 0xDEAD0DE => WDT-reset after write
AUTO_RESET_MAGIC = 0x0DEAD0DE
ARM_MAGIC   = 0xA54E4B52
BULK_CHUNK  = 2048
PER_LAUNCH_BUDGET_S = 90         # eMMC may still be programming from previous
                                 # write when next launch's CMD1 polls; CMD1
                                 # outer loop is 3000 iters * up to ~5 ms inner
                                 # = ~15 s worst case; allow plenty of margin.


def vout(d, req, val, to=2000):
    d.ctrl_transfer(OUT, req, (val >> 16) & 0xffff, val & 0xffff, None, to)

def bulk_out(d, data, to=15000):
    n = d.write(EP_OUT, data, to)
    if n != len(data):
        raise IOError(f"bulk-out short {n}/{len(data)}")

def read_mem(d, addr, length, to=5000):
    vout(d, VR_SET_DATA_ADDRESS, addr)
    vout(d, VR_SET_DATA_LENGTH, length)
    return bytes(d.read(EP_IN, length, to))

def upload_to_tcm(d, payload):
    off = 0
    while off < len(payload):
        n = min(BULK_CHUNK, len(payload) - off)
        vout(d, VR_SET_DATA_ADDRESS, TCM_PAYLOAD + off)
        vout(d, VR_SET_DATA_LENGTH, n)
        bulk_out(d, payload[off:off+n])
        off += n

def wait_for_return(d, budget_s):
    t0 = time.time()
    while time.time() - t0 < budget_s:
        try:
            v = struct.unpack("<I", read_mem(d, STATUS_ADDR, 4, to=1500))[0]
            if v != RUNNING:
                return v, time.time() - t0
        except Exception:
            pass
        time.sleep(0.05)
    return None, time.time() - t0

def launch_one_chunk_autoreset(d, spl, start_lba, payload, nblocks):
    """Upload SPL + payload, set ctl + AUTO_RESET magic, launch. SPL writes
    then triggers WDT reset so the device re-enumerates. Returns nothing
    useful — the caller waits for re-enumeration via wait_for_reenum().
    On any USB error during setup, raises so the caller can recover."""
    # Re-upload SPL every cycle: safer in case TCM got clobbered by the reset
    vout(d, VR_SET_DATA_ADDRESS, LOAD); vout(d, VR_SET_DATA_LENGTH, len(spl)); bulk_out(d, spl)
    # Upload payload to TCM
    upload_to_tcm(d, payload)
    # src addr
    vout(d, VR_SET_DATA_ADDRESS, SRC_ADDR); vout(d, VR_SET_DATA_LENGTH, 4)
    bulk_out(d, struct.pack("<I", TCM_PAYLOAD))
    # auto-reset magic
    vout(d, VR_SET_DATA_ADDRESS, AUTO_RESET_ADDR); vout(d, VR_SET_DATA_LENGTH, 4)
    bulk_out(d, struct.pack("<I", AUTO_RESET_MAGIC))
    # ctl stage/lba/nblk/arm
    for off, val in ((0, STAGE_WRITE_FULL), (4, start_lba), (8, nblocks), (0xc, ARM_MAGIC)):
        vout(d, VR_SET_DATA_ADDRESS, CTL_ADDR + off); vout(d, VR_SET_DATA_LENGTH, 4)
        bulk_out(d, struct.pack("<I", val))
    # launch
    vout(d, VR_PROGRAM_START1, EXEC)


def _sysfs_find_matches():
    """Scan /sys/bus/usb/devices/* for VID:PID matches, return list of
    (bus, address) tuples."""
    import os as _os, glob as _glob
    out = []
    for p in _glob.glob("/sys/bus/usb/devices/*/idVendor"):
        try:
            with open(p) as f: vid_s = f.read().strip()
            d = _os.path.dirname(p)
            with open(d + "/idProduct") as f: pid_s = f.read().strip()
            if int(vid_s, 16) == VID and int(pid_s, 16) == PID:
                with open(d + "/busnum") as f: bn = int(f.read().strip())
                with open(d + "/devnum") as f: dn = int(f.read().strip())
                out.append((bn, dn))
        except Exception:
            pass
    return out


def wait_for_reenum(old_d, prev_addr=None, timeout_s=30):
    """Wait for the Ingenic device to re-enumerate after a WDT reset.
    `old_d` is the pyusb device object for the pre-reset device; we release
    its resources so libusb can open the new one."""
    import usb.util as _util
    if old_d is not None:
        try:
            _util.dispose_resources(old_d)
        except Exception:
            pass
    t0 = time.time()
    last_log = 0
    seen_new_at = None
    while time.time() - t0 < timeout_s:
        matches = _sysfs_find_matches()
        new_match = None
        for bn, addr in matches:
            if prev_addr is None or addr != prev_addr:
                new_match = (bn, addr); break
        now = time.time()
        if now - last_log > 2:
            print(f"    [reenum t={now-t0:.1f}s] prev={prev_addr} sysfs={matches} new={new_match}", file=sys.stderr)
            last_log = now
        if new_match is not None:
            if seen_new_at is None:
                seen_new_at = now
            if now - seen_new_at > 0.3:
                # Libusb's device list within a long-running process can be
                # stale after re-enum. Enumerate ALL VID:PID matches and pick
                # the one whose address matches sysfs.
                try:
                    cands = list(usb.core.find(find_all=True, idVendor=VID, idProduct=PID))
                    for d in cands:
                        if d.address == new_match[1]:
                            return d
                    # None of the returned handles matched — libusb is stale.
                    # Try to force a refresh by creating a new backend context.
                    import usb.backend.libusb1 as _l1
                    _l1._LIBUSB_BACKEND = None   # force new ctx on next call
                except Exception as e:
                    print(f"    [reenum] find failed: {e}", file=sys.stderr)
        time.sleep(0.05)
    raise RuntimeError(f"device did not re-enumerate within {timeout_s}s "
                       f"(prev_addr={prev_addr}, sysfs matches now: {_sysfs_find_matches()})")

def upload_spl(d):
    """Upload the SPL binary into TCM at LOAD. Must be done once per power-cycle."""
    spl = open(SPL, "rb").read()
    vout(d, VR_SET_DATA_ADDRESS, LOAD)
    vout(d, VR_SET_DATA_LENGTH, len(spl))
    bulk_out(d, spl)
    return len(spl)


def open_device_fresh(label):
    """Wait for the device to re-enumerate in download mode, upload SPL.
    In a non-tty session, exit with code 2 after saving state so a shell
    wrapper can prompt the human, power-cycle, and re-run us for resume."""
    print(f"\n[!] {label}", file=sys.stderr)
    if sys.stdin.isatty():
        print("    Power-cycle into USB download mode (BOOT 1+2 shorted), then press Enter.",
              file=sys.stderr)
        try: input("")
        except EOFError: pass
    else:
        print("    Non-interactive session: exiting with code 2. "
              "Power-cycle the printer and re-run pyflash (it resumes from state).",
              file=sys.stderr)
        sys.exit(2)
    while True:
        d = usb.core.find(idVendor=VID, idProduct=PID)
        if d is not None:
            try:
                ci = bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode("ascii", "replace")
                print(f"[dev] {ci}", file=sys.stderr)
                n = upload_spl(d)
                print(f"[spl] uploaded {n} bytes", file=sys.stderr)
                return d
            except Exception:
                pass
        time.sleep(0.2)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("start_lba", type=lambda s: int(s, 0))
    ap.add_argument("infile")
    ap.add_argument("--state", default=None, help="progress JSON (auto-named from infile)")
    ap.add_argument("--verify", action="store_true", help="read-back and md5 after flash")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    payload = open(args.infile, "rb").read()
    if len(payload) % 512:
        sys.exit(f"payload size {len(payload)} is not a multiple of 512")
    total_bytes = len(payload)
    total_blocks = total_bytes // 512
    total_chunks = (total_bytes + TCM_CHUNK - 1) // TCM_CHUNK
    full_sha = hashlib.sha256(payload).hexdigest()

    if args.start_lba < 34 and os.environ.get("ALLOW_GPT") != "1":
        sys.exit(f"refusing to write LBA {args.start_lba} (GPT range). Set ALLOW_GPT=1 to override.")

    state_path = args.state or (args.infile + f".flash_state_lba{args.start_lba}.json")
    state = {}
    if os.path.exists(state_path):
        state = json.loads(open(state_path).read())
        if state.get("infile_sha256") != full_sha or state.get("start_lba") != args.start_lba:
            sys.exit(f"state file {state_path} is for a different flash; delete it to start over")
    next_chunk = state.get("next_chunk", 0)
    launches_this_cycle = 0

    print(f"[info] {args.infile}  size={total_bytes}  blocks={total_blocks}  sha256={full_sha}")
    print(f"[info] target LBA {args.start_lba}..{args.start_lba + total_blocks - 1}")
    print(f"[info] chunks {total_chunks} × {TCM_CHUNK} B  resume from chunk {next_chunk}")
    if args.dry_run:
        return

    spl = open(SPL, "rb").read()
    d = usb.core.find(idVendor=VID, idProduct=PID)
    if d is None:
        d = open_device_fresh("device not enumerated")
    else:
        try:
            ci = bytes(d.ctrl_transfer(IN, VR_GET_CPU_INFO, 0, 0, 8, 1000)).decode("ascii", "replace")
            print(f"[dev] {ci}", file=sys.stderr)
        except Exception as e:
            sys.exit(f"[halt] initial cpu_info failed: {e}")

    import subprocess
    CHUNK_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pyflash_chunk.py")

    def _current_addr():
        ms = _sysfs_find_matches()
        return ms[0][1] if ms else None

    def _wait_reenum_sysfs(prev_addr, timeout_s=60):
        t = time.time()
        last_log = 0
        while time.time() - t < timeout_s:
            a = _current_addr()
            if a is not None and a != prev_addr:
                time.sleep(0.2)  # let udev settle
                return a
            now = time.time()
            if now - last_log > 5:
                print(f"    [reenum t={now-t:.1f}s] prev={prev_addr} now={a}", file=sys.stderr)
                last_log = now
            time.sleep(0.05)
        return None

    t_start = time.time()
    while next_chunk < total_chunks:
        off = next_chunk * TCM_CHUNK
        chunk_len = min(TCM_CHUNK, total_bytes - off)
        lba = args.start_lba + (off // 512)
        prev_addr = _current_addr()
        if prev_addr is None:
            print(f"\n[err] no device before chunk {next_chunk}", file=sys.stderr)
            json.dump({"infile_sha256": full_sha, "start_lba": args.start_lba,
                       "next_chunk": next_chunk, "launches_this_cycle": launches_this_cycle,
                       "ts": time.time()}, open(state_path, "w"))
            sys.exit(2)
        # Fork a fresh python child to launch this one chunk — avoids
        # libusb device-list staleness across WDT resets.
        r = subprocess.run(["python3", "-u", CHUNK_SCRIPT, str(lba),
                            "--infile", args.infile,
                            "--offset", str(off),
                            "--len", str(chunk_len)],
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            print(f"\n[err] chunk {next_chunk}/{total_chunks} (lba {lba}) rc={r.returncode}: {r.stderr.strip()}", file=sys.stderr)
            json.dump({"infile_sha256": full_sha, "start_lba": args.start_lba,
                       "next_chunk": next_chunk, "launches_this_cycle": launches_this_cycle,
                       "ts": time.time()}, open(state_path, "w"))
            sys.exit(2)
        # Wait for WDT re-enum before next chunk
        new_addr = _wait_reenum_sysfs(prev_addr, timeout_s=60)
        if new_addr is None:
            print(f"\n[err] no re-enum after chunk {next_chunk} (lba {lba}); prev_addr={prev_addr}", file=sys.stderr)
            json.dump({"infile_sha256": full_sha, "start_lba": args.start_lba,
                       "next_chunk": next_chunk, "launches_this_cycle": launches_this_cycle,
                       "ts": time.time()}, open(state_path, "w"))
            sys.exit(2)
        launches_this_cycle += 1
        next_chunk += 1
        if next_chunk % 16 == 0 or next_chunk == total_chunks:
            elapsed = time.time() - t_start
            rate = (next_chunk - state.get("next_chunk", 0)) * TCM_CHUNK / max(elapsed, 0.001) / 1024
            remain = (total_chunks - next_chunk) * TCM_CHUNK / max(rate*1024, 1)
            sys.stdout.write(f"\r  chunk {next_chunk}/{total_chunks}  "
                             f"{next_chunk*TCM_CHUNK/1024:.0f}/{total_bytes/1024:.0f} KiB  "
                             f"{rate:.1f} KiB/s  ETA {remain:.0f}s  launches/cycle={launches_this_cycle}")
            sys.stdout.flush()
            json.dump({"infile_sha256": full_sha, "start_lba": args.start_lba,
                       "next_chunk": next_chunk, "launches_this_cycle": launches_this_cycle,
                       "ts": time.time()}, open(state_path, "w"))
    print()
    print(f"[done] wrote {total_bytes} bytes in {time.time()-t_start:.1f}s")
    os.remove(state_path)

    if args.verify:
        print("[verify] NOT implemented inline; use pyread.py after a power-cycle.")


if __name__ == "__main__":
    main()
