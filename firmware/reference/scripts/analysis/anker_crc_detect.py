#!/usr/bin/env python3
"""Figure out which CRC-16 Anker's Marlin uses for the @CMD*CRC framing.

We have a known corpus of (cmd, crc) pairs extracted from the decrypted
maker_app.log. Try every common 16-bit CRC variant with several
input-byte choices and see which one matches ALL pairs.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass


# (payload-shown-in-log, crc-shown-in-log).
# Payload is exactly what sits between '@' and '*' in the wire line.
KNOWN = [
    ("M114",              0xE5FC),
    ("M3003 V334",        0x3DA8),
    ("G91",               0x0142),
    ("G90",               0x1163),
    ("G28 X Y Z",         0xC577),
    ("M290 Z0.000",       0x9BBF),
    ("M3035 H0",          0x4857),
    ("M3011 S1",          0x098D),
    ("G0 X10.0 F3000",    0x9F38),
    ("M116",              0xC5BE),
    ("G0 X-10.0 F3000",   0x7617),
    ("M155 S3",           0x39C5),
    ("M221",              0xB95A),
    ("M290 Z0",           0x4AB0),
    ("M420 S1",           0x8117),
    ("M3003 V%d",         None),  # placeholder — not a real target
]
KNOWN = [k for k in KNOWN if k[1] is not None]


def _reflect(v: int, width: int) -> int:
    out = 0
    for _ in range(width):
        out = (out << 1) | (v & 1)
        v >>= 1
    return out


def crc16(data: bytes, poly: int, init: int, refin: bool, refout: bool, xorout: int) -> int:
    crc = init
    for b in data:
        if refin:
            b = _reflect(b, 8)
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ poly) if (crc & 0x8000) else (crc << 1)
            crc &= 0xFFFF
    if refout:
        crc = _reflect(crc, 16)
    return crc ^ xorout


# A grab-bag of well-known 16-bit CRC variants.
VARIANTS = {
    # name               (poly,   init,   refin, refout, xorout)
    "CRC-16/XMODEM":     (0x1021, 0x0000, False, False, 0x0000),
    "CRC-16/CCITT-FALSE":(0x1021, 0xFFFF, False, False, 0x0000),
    "CRC-16/KERMIT":     (0x1021, 0x0000, True,  True,  0x0000),
    "CRC-16/MCRF4XX":    (0x1021, 0xFFFF, True,  True,  0x0000),
    "CRC-16/X-25":       (0x1021, 0xFFFF, True,  True,  0xFFFF),
    "CRC-16/GENIBUS":    (0x1021, 0xFFFF, False, False, 0xFFFF),
    "CRC-16/MODBUS":     (0x8005, 0xFFFF, True,  True,  0x0000),
    "CRC-16/IBM-ARC":    (0x8005, 0x0000, True,  True,  0x0000),
    "CRC-16/USB":        (0x8005, 0xFFFF, True,  True,  0xFFFF),
    "CRC-16/CMS":        (0x8005, 0xFFFF, False, False, 0x0000),
    "CRC-16/DNP":        (0x3D65, 0x0000, True,  True,  0xFFFF),
    "CRC-16/EN-13757":   (0x3D65, 0x0000, False, False, 0xFFFF),
    "CRC-16/DECT-R":     (0x0589, 0x0000, False, False, 0x0001),
    "CRC-16/T10-DIF":    (0x8BB7, 0x0000, False, False, 0x0000),
    "CRC-16/MAXIM":      (0x8005, 0x0000, True,  True,  0xFFFF),
}


@dataclass
class Match:
    variant: str
    input_choice: str

    def __str__(self) -> str:
        return f"{self.variant:22}  input={self.input_choice}"


def try_all() -> list[Match]:
    """For each variant × each input transform, check if it matches ALL known pairs."""
    # Input transform choices: what bytes get fed in?
    def make_variants(payload: str) -> dict[str, bytes]:
        p = payload.encode("ascii")
        return {
            "payload_only":       p,
            "payload+@":          b"@" + p,
            "payload+\\n":        p + b"\n",
            "payload+@+\\n":      b"@" + p + b"\n",
            "payload+*":          p + b"*",
            "payload+@+*":        b"@" + p + b"*",
            "payload+*0000":      p + b"*0000",
            "payload+@+*0000":    b"@" + p + b"*0000",
        }

    hits: list[Match] = []
    for vname, (poly, init, refin, refout, xor) in VARIANTS.items():
        for input_name in make_variants("x").keys():
            all_ok = True
            for (payload, expected) in KNOWN:
                inp = make_variants(payload)[input_name]
                got = crc16(inp, poly, init, refin, refout, xor)
                if got != expected:
                    all_ok = False
                    break
            if all_ok:
                hits.append(Match(variant=vname, input_choice=input_name))
    return hits


def main() -> int:
    print(f"Testing {len(VARIANTS)} CRC variants × 8 input transforms against "
          f"{len(KNOWN)} known pairs…")
    hits = try_all()
    if not hits:
        print("\nNO MATCH across all known pairs.")
        print("Showing the top single-pair matches for diagnosis:\n")
        # Diagnostic: for each variant+input, count how many pairs match.
        scoreboard = []
        for vname, (poly, init, refin, refout, xor) in VARIANTS.items():
            for input_name in ["payload_only", "payload+@", "payload+\\n",
                               "payload+@+\\n", "payload+*", "payload+@+*",
                               "payload+*0000", "payload+@+*0000"]:
                def transform(p: str) -> bytes:
                    b = p.encode("ascii")
                    if "@" in input_name: b = b"@" + b
                    if "\\n" in input_name: b = b + b"\n"
                    if "*0000" in input_name: b = b + b"*0000"
                    elif "*" in input_name: b = b + b"*"
                    return b
                ok = sum(
                    1 for (payload, expected) in KNOWN
                    if crc16(transform(payload), poly, init, refin, refout, xor) == expected
                )
                scoreboard.append((ok, vname, input_name))
        scoreboard.sort(reverse=True)
        for ok, vname, inp in scoreboard[:5]:
            print(f"  {ok}/{len(KNOWN)}  {vname:22}  input={inp}")
        return 1

    print(f"\nFound {len(hits)} variant(s) matching ALL known pairs:\n")
    for m in hits:
        print(f"  {m}")

    # Emit a drop-in Python function for the winner.
    winner = hits[0]
    poly, init, refin, refout, xor = VARIANTS[winner.variant]
    print(f"\nUse this in the probe script:\n")
    print(f"def anker_crc(payload: str) -> int:")
    print(f'    """{winner.variant}, input: {winner.input_choice}"""')
    print(f"    data = payload.encode('ascii')")
    if "@" in winner.input_choice:   print(f"    data = b'@' + data")
    if "\\n" in winner.input_choice: print(f"    data = data + b'\\n'")
    if "*0000" in winner.input_choice: print(f"    data = data + b'*0000'")
    elif "*" in winner.input_choice: print(f"    data = data + b'*'")
    print(f"    poly, init, refin, refout, xorout = "
          f"0x{poly:04X}, 0x{init:04X}, {refin}, {refout}, 0x{xor:04X}")
    print(f"    crc = init")
    print(f"    for b in data:")
    print(f"        if refin: b = int(bin(b)[2:].zfill(8)[::-1], 2)")
    print(f"        crc ^= b << 8")
    print(f"        for _ in range(8):")
    print(f"            crc = ((crc<<1)^poly) if (crc & 0x8000) else (crc<<1)")
    print(f"            crc &= 0xFFFF")
    print(f"    if refout: crc = int(bin(crc)[2:].zfill(16)[::-1], 2)")
    print(f"    return crc ^ xorout")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
