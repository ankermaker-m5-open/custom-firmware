#!/usr/bin/env python3
"""Read a large eMMC region via many TCM-only SPL launches, with WDT auto-reset
between each chunk. No manual power-cycle needed — BOOT pads must stay bridged.

Each chunk: fork pyread_chunk.py which uploads SPL, launches stage=14 to read
up to 16 KiB into TCM, drains TCM to outfile, triggers WDT from the host, and
exits. Parent waits for USB re-enum (via sysfs) and forks the next chunk.

Usage:
    pyread_tcm.py <start_lba> <total_blocks> <outfile> [--resume]

State file ('<outfile>.read_state.json') records next_chunk. On resume
starts from there. Delete the state file to start over.
"""
import os, sys, time, struct, json, hashlib, argparse, subprocess, glob

VID, PID = 0xa108, 0xeaef
CHUNK_BLOCKS = 32            # 16 KiB per launch (matches stage=14 cap)
CHUNK_BYTES  = CHUNK_BLOCKS * 512
CHUNK_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "pyread_chunk.py")


def _sysfs_find_matches():
    out = []
    for p in glob.glob("/sys/bus/usb/devices/*/idVendor"):
        try:
            with open(p) as f: vid_s = f.read().strip()
            dirn = os.path.dirname(p)
            with open(dirn + "/idProduct") as f: pid_s = f.read().strip()
            if int(vid_s, 16) == VID and int(pid_s, 16) == PID:
                with open(dirn + "/busnum") as f: bn = int(f.read().strip())
                with open(dirn + "/devnum") as f: dn = int(f.read().strip())
                out.append((bn, dn))
        except Exception:
            pass
    return out


def _current_addr():
    ms = _sysfs_find_matches()
    return ms[0][1] if ms else None


def _wait_reenum(prev_addr, timeout_s=60):
    t = time.time(); last_log = 0
    while time.time() - t < timeout_s:
        a = _current_addr()
        if a is not None and a != prev_addr:
            time.sleep(0.2)
            return a
        now = time.time()
        if now - last_log > 5:
            print(f"    [reenum t={now-t:.1f}s] prev={prev_addr} now={a}", file=sys.stderr)
            last_log = now
        time.sleep(0.05)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("start_lba",    type=lambda s: int(s, 0))
    ap.add_argument("total_blocks", type=lambda s: int(s, 0))
    ap.add_argument("outfile")
    ap.add_argument("--state", default=None)
    args = ap.parse_args()

    total_blocks  = args.total_blocks
    total_bytes   = total_blocks * 512
    total_chunks  = (total_blocks + CHUNK_BLOCKS - 1) // CHUNK_BLOCKS

    state_path = args.state or (args.outfile + ".read_state.json")
    state = {}
    if os.path.exists(state_path):
        state = json.loads(open(state_path).read())
        # sanity
        if state.get("start_lba") != args.start_lba or state.get("total_blocks") != total_blocks:
            sys.exit(f"state file {state_path} is for a different read; delete it to start over")
    next_chunk = state.get("next_chunk", 0)

    # Pre-size the outfile so we can seek & write at offset
    if not os.path.exists(args.outfile) or os.path.getsize(args.outfile) < total_bytes:
        with open(args.outfile, "ab") as f:
            cur = f.tell()
            if cur < total_bytes:
                f.write(b"\x00" * (total_bytes - cur))

    print(f"[info] reading LBA {args.start_lba}..{args.start_lba+total_blocks-1} "
          f"({total_bytes/1024:.1f} KiB in {total_chunks} chunks x {CHUNK_BYTES} B) -> {args.outfile}")
    print(f"[info] resume from chunk {next_chunk}")

    t_start = time.time()
    while next_chunk < total_chunks:
        off_bytes = next_chunk * CHUNK_BYTES
        nblk = min(CHUNK_BLOCKS, total_blocks - next_chunk * CHUNK_BLOCKS)
        lba  = args.start_lba + next_chunk * CHUNK_BLOCKS

        prev_addr = _current_addr()
        if prev_addr is None:
            print(f"\n[err] no device before chunk {next_chunk}", file=sys.stderr)
            json.dump({"start_lba": args.start_lba, "total_blocks": total_blocks,
                       "next_chunk": next_chunk, "ts": time.time()},
                      open(state_path, "w"))
            sys.exit(2)

        r = subprocess.run(["python3", "-u", CHUNK_SCRIPT,
                            str(lba), str(nblk), args.outfile, str(off_bytes)],
                           capture_output=True, text=True, timeout=60)
        # Keep last child stdout so the failing chunk's diagnostics survive
        try:
            open("/tmp/pyread_last_child.log", "w").write(
                f"chunk={next_chunk} lba={lba} rc={r.returncode}\n"
                f"=== stdout ===\n{r.stdout}\n=== stderr ===\n{r.stderr}\n")
        except Exception:
            pass
        if r.returncode != 0:
            print(f"\n[err] chunk {next_chunk}/{total_chunks} lba={lba} rc={r.returncode}: "
                  f"{(r.stderr or r.stdout).strip()}", file=sys.stderr)
            json.dump({"start_lba": args.start_lba, "total_blocks": total_blocks,
                       "next_chunk": next_chunk, "ts": time.time()},
                      open(state_path, "w"))
            sys.exit(2)

        new_addr = _wait_reenum(prev_addr, timeout_s=90)
        if new_addr is None:
            print(f"\n[err] no re-enum after chunk {next_chunk} lba={lba}; "
                  f"prev_addr={prev_addr}", file=sys.stderr)
            json.dump({"start_lba": args.start_lba, "total_blocks": total_blocks,
                       "next_chunk": next_chunk, "ts": time.time()},
                      open(state_path, "w"))
            sys.exit(2)

        next_chunk += 1
        if next_chunk % 4 == 0 or next_chunk == total_chunks:
            elapsed = time.time() - t_start
            done_this_run = next_chunk - state.get("next_chunk", 0)
            rate_kibs = (done_this_run * CHUNK_BYTES) / max(elapsed, 0.001) / 1024
            remain_s = (total_chunks - next_chunk) * CHUNK_BYTES / max(rate_kibs*1024, 1)
            sys.stdout.write(f"\r  chunk {next_chunk}/{total_chunks}  "
                             f"{next_chunk*CHUNK_BYTES/1024:.0f}/{total_bytes/1024:.0f} KiB  "
                             f"{rate_kibs:.1f} KiB/s  ETA {remain_s:.0f}s     ")
            sys.stdout.flush()
            json.dump({"start_lba": args.start_lba, "total_blocks": total_blocks,
                       "next_chunk": next_chunk, "ts": time.time()},
                      open(state_path, "w"))

    print()
    print(f"[done] read {total_bytes} bytes in {time.time()-t_start:.1f}s")
    # Hash for later diffing
    h = hashlib.sha256(open(args.outfile, "rb").read()).hexdigest()
    print(f"[sha256] {h}  {args.outfile}")
    try:
        os.remove(state_path)
    except FileNotFoundError:
        pass


if __name__ == "__main__":
    main()
