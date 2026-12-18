#!/usr/bin/env python3
"""Read a large eMMC region via multiple DRAM-backed SPL launches with WDT
reset between chunks. ~360 KiB/s (vs ~7 KiB/s for pyread_tcm.py).

Each chunk: fork pyread_dram_chunk.py which does one full SPL launch
(stage=12 CMD18 → DRAM), drains DRAM to outfile, then fires WDT via
stage=22. Parent watches sysfs for re-enum, forks next chunk.

Usage:
    pyread_dram.py <start_lba> <total_blocks> <outfile> [--chunk-blocks N]
"""
import os, sys, time, struct, json, hashlib, argparse, subprocess, glob

VID, PID = 0xa108, 0xeaef
DEFAULT_CHUNK_BLOCKS = 128            # 64 KiB per launch (proven safe for DRAM path)
CHUNK_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "pyread_dram_chunk.py")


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


def _wait_reenum(prev_addr, timeout_s=90):
    t = time.time(); last_log = 0
    while time.time() - t < timeout_s:
        a = _current_addr()
        if a is not None and a != prev_addr:
            time.sleep(0.3)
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
    ap.add_argument("--chunk-blocks", type=int, default=DEFAULT_CHUNK_BLOCKS,
                    help=f"blocks per SPL launch (default {DEFAULT_CHUNK_BLOCKS} = 8 MiB)")
    ap.add_argument("--state", default=None)
    args = ap.parse_args()

    chunk_blocks = args.chunk_blocks
    total_bytes  = args.total_blocks * 512
    chunk_bytes  = chunk_blocks * 512
    total_chunks = (args.total_blocks + chunk_blocks - 1) // chunk_blocks

    state_path = args.state or (args.outfile + ".read_state.json")
    state = {}
    if os.path.exists(state_path):
        state = json.loads(open(state_path).read())
        if (state.get("start_lba") != args.start_lba or
            state.get("total_blocks") != args.total_blocks or
            state.get("chunk_blocks") != chunk_blocks):
            sys.exit(f"state file {state_path} is for a different read; delete it to start over")
    next_chunk = state.get("next_chunk", 0)

    # Pre-size the outfile so chunks can seek-write
    if not os.path.exists(args.outfile) or os.path.getsize(args.outfile) < total_bytes:
        with open(args.outfile, "ab") as f:
            cur = f.tell()
            if cur < total_bytes:
                f.write(b"\x00" * (total_bytes - cur))

    print(f"[info] reading LBA {args.start_lba}..{args.start_lba+args.total_blocks-1} "
          f"({total_bytes/1024/1024:.1f} MiB in {total_chunks} launches "
          f"x {chunk_blocks} blocks = {chunk_bytes/1024/1024:.2f} MiB each)")
    print(f"[info] resume from chunk {next_chunk}")
    print(f"[info] output: {args.outfile}")

    t_start = time.time()
    while next_chunk < total_chunks:
        off_bytes = next_chunk * chunk_bytes
        nblk = min(chunk_blocks, args.total_blocks - next_chunk * chunk_blocks)
        lba  = args.start_lba + next_chunk * chunk_blocks

        prev_addr = _current_addr()
        if prev_addr is None:
            print(f"\n[err] no device before chunk {next_chunk}", file=sys.stderr)
            json.dump({"start_lba": args.start_lba, "total_blocks": args.total_blocks,
                       "chunk_blocks": chunk_blocks,
                       "next_chunk": next_chunk, "ts": time.time()},
                      open(state_path, "w"))
            sys.exit(2)

        # The SPL budget inside the child is sized to the chunk size,
        # plus drain time. Allow generously.
        child_timeout = max(300, nblk // 30 + 60)
        r = subprocess.run(["python3", "-u", CHUNK_SCRIPT,
                            str(lba), str(nblk), args.outfile, str(off_bytes)],
                           capture_output=True, text=True, timeout=child_timeout)
        try:
            open("/tmp/pyread_dram_last_child.log", "w").write(
                f"chunk={next_chunk} lba={lba} nblk={nblk} rc={r.returncode}\n"
                f"=== stdout ===\n{r.stdout}\n=== stderr ===\n{r.stderr}\n")
        except Exception:
            pass
        if r.returncode != 0:
            print(f"\n[err] chunk {next_chunk}/{total_chunks} lba={lba} rc={r.returncode}: "
                  f"{(r.stderr or r.stdout).strip()}", file=sys.stderr)
            json.dump({"start_lba": args.start_lba, "total_blocks": args.total_blocks,
                       "chunk_blocks": chunk_blocks,
                       "next_chunk": next_chunk, "ts": time.time()},
                      open(state_path, "w"))
            sys.exit(2)

        # Print the child's OK line (useful progress signal)
        ok_lines = [ln for ln in (r.stdout or "").splitlines() if ln.startswith("OK ")]
        if ok_lines:
            print(f"  {ok_lines[-1]}")

        new_addr = _wait_reenum(prev_addr, timeout_s=90)
        if new_addr is None:
            print(f"\n[err] no re-enum after chunk {next_chunk} lba={lba}; "
                  f"prev_addr={prev_addr}", file=sys.stderr)
            json.dump({"start_lba": args.start_lba, "total_blocks": args.total_blocks,
                       "chunk_blocks": chunk_blocks,
                       "next_chunk": next_chunk, "ts": time.time()},
                      open(state_path, "w"))
            sys.exit(2)

        next_chunk += 1
        elapsed = time.time() - t_start
        done_bytes = next_chunk * chunk_bytes
        rate_kibs = done_bytes / max(elapsed, 0.001) / 1024
        remain_s  = (total_chunks - next_chunk) * chunk_bytes / max(rate_kibs*1024, 1)
        print(f"  chunk {next_chunk}/{total_chunks}  "
              f"{done_bytes/1024/1024:.1f}/{total_bytes/1024/1024:.1f} MiB  "
              f"{rate_kibs:.0f} KiB/s  ETA {remain_s:.0f}s")
        json.dump({"start_lba": args.start_lba, "total_blocks": args.total_blocks,
                   "chunk_blocks": chunk_blocks,
                   "next_chunk": next_chunk, "ts": time.time()},
                  open(state_path, "w"))

    print(f"[done] read {total_bytes} bytes in {time.time()-t_start:.1f}s")
    h = hashlib.sha256(open(args.outfile, "rb").read()).hexdigest()
    print(f"[sha256] {h}  {args.outfile}")
    try:
        os.remove(state_path)
    except FileNotFoundError:
        pass


if __name__ == "__main__":
    main()
