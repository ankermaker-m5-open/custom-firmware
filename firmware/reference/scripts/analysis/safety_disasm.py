#!/usr/bin/env python3
"""Final safety cross-check with proper movw/movt pair detection.

ARM Cortex-M stores 32-bit constants three ways:
  (a) Word-aligned literal in .rodata, loaded via `ldr Rn, [pc, #imm]`
  (b) `movw Rn, #imm16` + `movt Rn, #imm16` — split 16-bit halves
  (c) `movs Rn, #imm8` + shift/add chains for small constants

We already covered (a) in v2. (b) is the common case for peripheral
base addresses that don't fit in 8-bit movs. Encoding of movw.w/movt.w
in THUMB2 is 4 bytes, little-endian, matching bit pattern:
  movw: f24? ???? — top byte 0xf2 or 0xf6, next nibble depends on Rd
  movt: f2c? ???? — top byte 0xf2 or 0xf6, with 'c' bit set

Simpler: just decode every 4-byte halfword pair and check for the
immediate encoding.
"""
import os
import struct
from pathlib import Path

FW = Path(os.environ.get("M5_FIRMWARE_DIR", os.path.expanduser("~/m5-firmware")) + "/decrypted/"
          "zip-contents/upgrade_tmp/boost/v3.1.25/boost_firmware.bin")
d = FW.read_bytes()


def decode_mov_imm16(hw1, hw2):
    """Decode a movw.w / movt.w instruction's 16-bit immediate, or None.

    T3 encoding of MOVW/MOVT:
      31..28: 1111
      27..21: 0010100 (MOVW)  or  0010110 (MOVT)
      20    : 0  (S flag always 0 for MOV imm16)
      ...    : imm4 (bits 19..16 of hw1 encode bits 15..12 of imm16)
      imm8   (bits 7..0 of hw2) = bits 7..0 of imm16
      imm3   (bits 14..12 of hw2) = bits 10..8 of imm16
      i      (bit 10 of hw1) = bit 11 of imm16

    Returns (is_movt, imm16, Rd) or None.
    """
    opcode_hw1 = hw1 & 0xFBF0    # strip i (bit 10) and Rd-related
    if opcode_hw1 == 0xF240:
        is_movt = False
    elif opcode_hw1 == 0xF2C0:
        is_movt = True
    else:
        return None

    i    = (hw1 >> 10) & 1
    imm4 = hw1 & 0xF
    imm3 = (hw2 >> 12) & 7
    imm8 = hw2 & 0xFF
    Rd   = (hw2 >> 8) & 0xF
    imm16 = (imm4 << 12) | (i << 11) | (imm3 << 8) | imm8
    return is_movt, imm16, Rd


# Scan the binary byte-by-byte for mov imm16 pairs that reconstruct a
# target 32-bit value.
def find_movw_movt_pairs(targets):
    """For each target u32, find movw+movt pairs that build it.

    Scan 4-byte-aligned halfword positions. Record positions where a
    movw loading low16 is immediately followed by a movt (on same Rd)
    loading high16, reconstructing the target.
    """
    hits = {t: 0 for t in targets}
    # Pre-split targets into (low16, high16, value) for fast lookup.
    tlow = {}   # low16 → list of (high16, full)
    for t in targets:
        tlow.setdefault(t & 0xFFFF, []).append(((t >> 16) & 0xFFFF, t))

    pos = 0
    while pos + 8 <= len(d):
        hw1 = struct.unpack("<H", d[pos:pos+2])[0]
        hw2 = struct.unpack("<H", d[pos+2:pos+4])[0]
        r = decode_mov_imm16(hw1, hw2)
        if r is not None and not r[0]:  # MOVW (low 16)
            _, imm_lo, Rd_lo = r
            if imm_lo in tlow:
                # Look ahead for MOVT on same Rd within a reasonable window
                # (compiler nearly always emits them adjacent).
                for ahead in range(2, 24, 2):
                    if pos + 4 + ahead > len(d): break
                    nhw1 = struct.unpack("<H", d[pos+2+ahead:pos+4+ahead])[0]
                    nhw2 = struct.unpack("<H", d[pos+4+ahead:pos+6+ahead])[0] if pos+6+ahead <= len(d) else 0
                    rr = decode_mov_imm16(nhw1, nhw2)
                    if rr is None: continue
                    is_movt, imm_hi, Rd_hi = rr
                    if is_movt and Rd_hi == Rd_lo:
                        # reconstruct
                        full = (imm_hi << 16) | imm_lo
                        for cand_hi, cand_full in tlow[imm_lo]:
                            if cand_full == full:
                                hits[cand_full] += 1
                        break
        pos += 2
    return hits


def count_le32(val):
    needle = struct.pack("<I", val & 0xFFFFFFFF)
    a = u = 0
    i = 0
    while True:
        j = d.find(needle, i)
        if j < 0: break
        if j % 4 == 0: a += 1
        else:          u += 1
        i = j + 1
    return a, u


# Target peripheral bases
PERIPHS = {
    "IWDG   (watchdog)":        0x40003000,
    "GPIOA":                    0x40020000,
    "GPIOB":                    0x40020400,
    "GPIOC":                    0x40020800,
    "GPIOD":                    0x40020C00,
    "GPIOE":                    0x40021000,
    "USART1 (Linux serial)":    0x40011000,
    "USART3 (nozzle gateway)":  0x40004800,
    "UART4  (debug)":           0x40004C00,
    "ADC1 (thermistors)":       0x40012000,
    "ADC3":                     0x40012200,
    "RCC   (clock control)":    0x40023800,
    "FLASH_IF":                 0x40023C00,
    "SYSCFG":                   0x40013800,
    "DMA2":                     0x40026400,
    "TIM2":                     0x40000000,
    "SPI1":                     0x40013000,
    "SDIO":                     0x40012C00,
}

print("[+] scanning for movw+movt pairs targeting peripheral base addresses…")
pair_hits = find_movw_movt_pairs(list(PERIPHS.values()))

print(f"\n{'PERIPHERAL':30} {'BASE':12} {'U32-LE':10} {'movw+movt':12}")
print("-" * 70)
total_evidence = 0
for name, base in PERIPHS.items():
    a, u = count_le32(base)
    pairs = pair_hits[base]
    total = a + u + pairs
    flag = "✅" if total else "❌"
    if total: total_evidence += 1
    print(f"{flag} {name:28} 0x{base:08x}  u32={a+u:<6}  movw+movt={pairs}")

print(f"\n[+] {total_evidence}/{len(PERIPHS)} peripheral bases evidenced in binary.")

# ---------- Now safety sign-off summary ----------
print("\n\n==== Safety verdict ====")

# Strings proving safety features are wired
SAFETY_STRINGS = {
    "Thermal MAXTEMP shutdown":   b"MAXTEMP triggered",
    "Thermal MINTEMP shutdown":   b"MINTEMP triggered",
    "Emergency halt system":      b"system stopped!",
    "Two-stage bed thermal":      b"Demage:2 bed",
    "Two-stage hotend thermal":   b"Demage:2 hotend",
    "Hotend shock error":         b"hotend: shock error",
    "NO_MOTION_BEFORE_HOMING":    b"Home %s%s%s First",
    "Homing error reporting":    b"Error:Homing Error",
    "Probe failure":              b"Probing Failed",
    "Mesh bounds check":          b"Error:Mesh point out of range",
    "Cold extrusion prevent":     b"cold extrusion prevented",
    "Over-extrusion prevent":     b"too long extrusion prevented",
    "PID autotune guard":         b"PID Autotune failed",
    "Heater ADC bounds":          b"heater adc range exceed",
    "EEPROM CRC integrity":       b"eeprom CRC mismatch",
    "Watchdog reset detection":   b"Watchdog Reset",
    "UART CRC detection":         b"crc collision",
    "UART queue overflow":        b"Insufficient queue space",
    "Multi-pack timeout":         b"Multi pack recv timeout",
    "Multi-pack size check":      b"Multi pack too long",
    "Firmware CRC mismatch":      b"Crc check failed",
    "Nozzle disconnect":          b"disconnect with nozzle",
}
all_pass = True
for label, needle in SAFETY_STRINGS.items():
    n = d.count(needle)
    mark = "✅" if n else "❌"
    if not n: all_pass = False
    print(f"  {mark} {label:35} ({n}x)")

print()
print(f"OVERALL: {'🟢 All safety signals present.' if all_pass else '🔴 Some safety signals MISSING — do NOT proceed.'}")
