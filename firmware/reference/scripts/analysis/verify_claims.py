#!/usr/bin/env python3
"""Verify each of our Marlin-catalog claims against the firmware binaries.

For every claim we made in docs/marlin/anker-custom-mcodes.md, do one of:
  - grep: look for a specific string in the binary
  - context: pull nearby printable strings around the hit
  - compare: diff between v3.1.25 (running) and v3.2.2 (staged) binaries

Output is a table: CLAIM | STATUS | EVIDENCE.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

BOOST = Path(os.environ.get("M5_FIRMWARE_DIR", os.path.expanduser("~/m5-firmware")) + "/decrypted/"
             "zip-contents/upgrade_tmp/boost/v3.1.25/boost_firmware.bin")
MARLIN = Path(os.environ.get("M5_FIRMWARE_DIR", os.path.expanduser("~/m5-firmware")) + "/decrypted/"
              "zip-contents/upgrade_tmp/marlin/v3.2.2/marlin_firmware.bin")
NOZZLE = Path(os.environ.get("M5_FIRMWARE_DIR", os.path.expanduser("~/m5-firmware")) + "/decrypted/"
              "zip-contents/upgrade_tmp/nozzle/v1.0.43/nozzle_firmware.bin")


def load(p: Path) -> bytes:
    return p.read_bytes()


PRINTABLE_RE = re.compile(rb"[\x20-\x7e]{4,}")


def context(blob: bytes, needle: bytes, radius: int = 96) -> list[str]:
    """Return printable strings from a window around every occurrence."""
    hits: list[str] = []
    i = 0
    while True:
        j = blob.find(needle, i)
        if j < 0:
            break
        ctx = blob[max(0, j - radius):j + len(needle) + radius]
        parts = [p.decode() for p in PRINTABLE_RE.findall(ctx)]
        hits.append(f"@0x{j:08x}: " + " | ".join(parts))
        i = j + 1
    return hits


def count_occurrences(blob: bytes, needle: bytes) -> int:
    return len(context(blob, needle, radius=0))


def claim(name: str, status: str, evidence: str) -> None:
    status_colored = {
        "CONFIRMED":   f"\033[32mCONFIRMED\033[0m",
        "REJECTED":    f"\033[31mREJECTED\033[0m",
        "PARTIAL":     f"\033[33mPARTIAL\033[0m",
        "REFINED":     f"\033[36mREFINED\033[0m",
    }.get(status, status)
    print(f"\n[{status_colored}] {name}")
    for line in evidence.splitlines():
        print(f"  {line}")


def main():
    b_boost  = load(BOOST)
    b_marlin = load(MARLIN)
    b_nozzle = load(NOZZLE)

    print(f"boost   {BOOST.name:30s}  {len(b_boost)} bytes")
    print(f"marlin  {MARLIN.name:30s}  {len(b_marlin)} bytes")
    print(f"nozzle  {NOZZLE.name:30s}  {len(b_nozzle)} bytes")

    # ────────────────────────────────────────────────────────────────
    # Claim 1: boost and marlin share the same ARM reset vectors
    # ────────────────────────────────────────────────────────────────
    v_boost  = b_boost[:16]
    v_marlin = b_marlin[:16]
    claim(
        "boost + marlin share ARM reset vectors (same codebase, diff version)",
        "CONFIRMED" if v_boost == v_marlin else "REJECTED",
        f"boost  first 16: {v_boost.hex()}\n"
        f"marlin first 16: {v_marlin.hex()}",
    )

    # ────────────────────────────────────────────────────────────────
    # Claim 2: CRC-16/XMODEM over payload bytes (no framing in CRC input)
    # ────────────────────────────────────────────────────────────────
    # Re-run against a few known pairs.
    def crc_xmodem(data: bytes) -> int:
        c = 0
        for b in data:
            c ^= b << 8
            for _ in range(8):
                c = ((c << 1) ^ 0x1021) if (c & 0x8000) else (c << 1)
                c &= 0xFFFF
        return c
    checks = [(b"M114", 0xE5FC), (b"G90", 0x1163), (b"M3003 V334", 0x3DA8)]
    ok_checks = [crc_xmodem(p) == e for p, e in checks]
    claim(
        "CRC = CRC-16/XMODEM(payload)  — not from binary, from empirical pairs",
        "CONFIRMED" if all(ok_checks) else "REJECTED",
        "\n".join(f"  '{p.decode():>14}' -> computed={crc_xmodem(p):04X} expected={e:04X}"
                  for p, e in checks),
    )

    # ────────────────────────────────────────────────────────────────
    # Claim 3: M3xxx strings — presence in boost vs. marlin
    # ────────────────────────────────────────────────────────────────
    m3_codes = ["M3001", "M3002", "M3003", "M3004", "M3005", "M3006",
                "M3007", "M3008", "M3009", "M3010", "M3011", "M3013",
                "M3015", "M3016", "M3020", "M3030", "M3032", "M3033",
                "M3034", "M3035"]
    missing = []
    for code in m3_codes:
        n = count_occurrences(b_boost, code.encode())
        m = count_occurrences(b_marlin, code.encode())
        if n == 0 and m == 0:
            missing.append(code)
        # we'll report individually below
    if missing:
        claim("All M3xxx catalog codes exist in at least one binary",
              "PARTIAL",
              f"NOT FOUND in either binary: {', '.join(missing)}")
    else:
        claim("All M3xxx catalog codes exist in at least one binary",
              "CONFIRMED",
              f"All 20 codes present (M3001..M3035). Counts per binary:\n"
              + "\n".join(f"  {c}: boost={count_occurrences(b_boost,c.encode())} marlin={count_occurrences(b_marlin,c.encode())}"
                          for c in m3_codes))

    # ────────────────────────────────────────────────────────────────
    # Claim 4: M2022 = home X; M2023 = home Y — look for handler clues
    # ────────────────────────────────────────────────────────────────
    # Live-proved via sensorless echo, not binary — but binary should not
    # contradict. The strings M2022..M2025 should be present as parser literals.
    for code in ["M2021", "M2022", "M2023", "M2024", "M2025"]:
        in_boost  = count_occurrences(b_boost,  code.encode())
        in_marlin = count_occurrences(b_marlin, code.encode())
        claim(f"{code} present as parser literal",
              "CONFIRMED" if in_boost or in_marlin else "REJECTED",
              f"boost: {in_boost} hit(s), marlin: {in_marlin} hit(s)")

    # ────────────────────────────────────────────────────────────────
    # Claim 5: M115 is REJECTED by the running firmware
    # ────────────────────────────────────────────────────────────────
    #   - The FIRMWARE_NAME banner string exists
    #   - But no M115 handler wired → "Unknown command"
    # Hard to prove negative from binary alone, so just show presence of the
    # banner string + absence of any explicit M115 handler.
    has_banner = b"FIRMWARE_NAME:" in b_boost or b"FIRMWARE_NAME:" in b_marlin
    claim(
        "FIRMWARE_NAME banner exists in binary (but handler reportedly removed)",
        "CONFIRMED" if has_banner else "REJECTED",
        f"FIRMWARE_NAME found in boost={b'FIRMWARE_NAME:' in b_boost} "
        f"marlin={b'FIRMWARE_NAME:' in b_marlin}  "
        f"(parser rejection is live-observed; binary alone can't disprove the handler)",
    )

    # ────────────────────────────────────────────────────────────────
    # Claim 6: TMC stallguard thresholds we observed (500, 520, 2000)
    #           — does the binary contain hints of these numeric constants?
    # ────────────────────────────────────────────────────────────────
    # These are probably in the .rodata as little-endian int32. Hard to
    # grep with strings — try finding "500" / "520" / "2000" as text first,
    # then try le32 patterns.
    def find_le32(blob: bytes, val: int) -> int:
        pat = val.to_bytes(4, "little")
        return blob.count(pat)
    for v in [500, 520, 2000]:
        bs = find_le32(b_boost, v)
        ms = find_le32(b_marlin, v)
        claim(f"integer {v} appears as LE32 in binary (candidate threshold)",
              "CONFIRMED" if bs or ms else "REJECTED",
              f"boost: {bs}x, marlin: {ms}x  (not definitive — many constants)")

    # ────────────────────────────────────────────────────────────────
    # Claim 7: G28 state-machine echoes exist as string literals
    # ────────────────────────────────────────────────────────────────
    g28_echoes = [
        b"start-sensorless",
        b"end-sensorless",
        b"save_hominng_current",   # note Anker's typo
        b"restore_hominng_current",
        b"stepping_mode",
        b"homing_threshold",
        b"endstop-hitZ1",
        b"endstop-hitZ2",
        b"z1_align",
        b"z2_align",
        b"probe_start",
        b"Z homing first",
        b"Probe Z at",
        b"current bed leveling state",
        b" trigger!!",
    ]
    for s in g28_echoes:
        bn = count_occurrences(b_boost, s)
        mn = count_occurrences(b_marlin, s)
        status = "CONFIRMED" if bn or mn else "REJECTED"
        claim(f"G28 echo {s.decode()!r}", status,
              f"boost: {bn}x, marlin: {mn}x")

    # ────────────────────────────────────────────────────────────────
    # Claim 8: M3011 only has S0 and S1 wired (we tested S2/S10/S255 silent)
    # ────────────────────────────────────────────────────────────────
    # Look for handler hints: uart_nozzle_tx_sw_ver_get etc.
    for s in [b"uart_nozzle_tx_sw_ver_get",
              b"ANKER_V8111_BOOT_V",
              b"M3011 uart_nozzle"]:
        bn = count_occurrences(b_boost, s)
        mn = count_occurrences(b_marlin, s)
        claim(f"M3011 helper string {s.decode()!r}",
              "CONFIRMED" if bn or mn else "REJECTED",
              f"boost: {bn}x, marlin: {mn}x")

    # ────────────────────────────────────────────────────────────────
    # Claim 9: nozzle board = separate STM32, flashed via M3011 gateway
    # ────────────────────────────────────────────────────────────────
    is_arm_m = b_nozzle[:4] != b_boost[:4]    # different reset vectors
    has_softver = b"software_version:" in b_nozzle or b"software_version" in b_nozzle
    claim(
        "Nozzle is a separate MCU (own firmware, own reset vectors)",
        "CONFIRMED" if is_arm_m else "REJECTED",
        f"nozzle reset vectors: {b_nozzle[:16].hex()}\n"
        f"boost  reset vectors: {b_boost[:16].hex()}\n"
        f"'software_version' present in nozzle fw: {has_softver}",
    )

    # ────────────────────────────────────────────────────────────────
    # Claim 10: "a-STOPDDD!" comes from the %c-STOPDDD format in boost only
    # ────────────────────────────────────────────────────────────────
    in_boost  = b"%c-STOPDDD!" in b_boost
    in_marlin = b"%c-STOPDDD!" in b_marlin
    in_nozzle = b"%c-STOPDDD!" in b_nozzle
    claim(
        "'%c-STOPDDD!' format string exists",
        "CONFIRMED" if (in_boost or in_marlin) else "REJECTED",
        f"boost: {in_boost}  marlin: {in_marlin}  nozzle: {in_nozzle}\n"
        f"(The v3.2.2 marlin build may have refactored this echo — check)",
    )

    # ────────────────────────────────────────────────────────────────
    # Claim 11: `pin name is invalid` spam is benign TMC configuration
    # ────────────────────────────────────────────────────────────────
    pin_spam_count_boost = count_occurrences(b_boost, b"pin name is invalid")
    pin_spam_count_marlin = count_occurrences(b_marlin, b"pin name is invalid")
    claim(
        "'pin name is invalid' is a single format string (not many diff errors)",
        "CONFIRMED" if pin_spam_count_boost <= 2 else "PARTIAL",
        f"boost: {pin_spam_count_boost} literal(s), marlin: {pin_spam_count_marlin}\n"
        f"(low count means it's one %s print that fires many times at runtime)",
    )

    # ────────────────────────────────────────────────────────────────
    # Claim 12: boot handshake sequence our script observed, byte-for-byte
    # ────────────────────────────────────────────────────────────────
    # maker_app_sample binary ships the observed @CMD*CRC frames literally.
    MAKER_APP = Path(os.environ.get("M5_CAPTURES_DIR", os.path.join(os.environ.get("M5_RESEARCH") or os.path.expanduser("~/m5-research"), "captures")) + "/"
                     "maker_app_sample-20261208/maker_app_sample")
    if MAKER_APP.exists():
        m = load(MAKER_APP)
        for s in [b"M3003 V",
                  b"M3011 S1",
                  b"M3035 H",
                  b"M155 S3",
                  b"M420 S1"]:
            n = count_occurrences(m, s)
            claim(f"maker_app sends '{s.decode()}' format",
                  "CONFIRMED" if n else "REJECTED",
                  f"maker_app_sample: {n}x")

    # ────────────────────────────────────────────────────────────────
    # Claim 13: v3.1.25 "boost" vs. v3.2.2 "marlin" — what's different?
    # ────────────────────────────────────────────────────────────────
    v_boost_ver = b"V8111_V3.1.25" in b_boost
    v_marlin_ver = b"V8111_V3.2.2" in b_marlin
    claim(
        "Firmware version strings match OTA directory names",
        "CONFIRMED" if (v_boost_ver and v_marlin_ver) else "REJECTED",
        f"'V8111_V3.1.25' in boost: {v_boost_ver}\n"
        f"'V8111_V3.2.2' in marlin: {v_marlin_ver}",
    )

    # String-level diff: which strings appear in only one binary.
    s_boost  = set(s.group(0) for s in PRINTABLE_RE.finditer(b_boost))
    s_marlin = set(s.group(0) for s in PRINTABLE_RE.finditer(b_marlin))
    only_boost  = s_boost  - s_marlin
    only_marlin = s_marlin - s_boost
    claim(
        "Strings diff (boost 3.1.25 vs marlin 3.2.2)",
        "REFINED",
        f"strings only in boost 3.1.25: {len(only_boost)}\n"
        f"strings only in marlin 3.2.2: {len(only_marlin)}\n"
        f"sample boost-only (first 10):\n"
        + "\n".join(f"  {s.decode(errors='replace')!r}" for s in sorted(only_boost, key=len, reverse=True)[:10])
        + f"\nsample marlin-only (first 10):\n"
        + "\n".join(f"  {s.decode(errors='replace')!r}" for s in sorted(only_marlin, key=len, reverse=True)[:10]),
    )

    print()


if __name__ == "__main__":
    main()
