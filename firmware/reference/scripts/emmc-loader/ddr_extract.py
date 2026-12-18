#!/usr/bin/env python3
"""Scan a MIPS SPL binary for Ingenic X2000 DDR register writes and extract
the DDR parameter values actually used.

Strategy:
  1. Search for every occurrence of DDR controller base addresses as 32-bit
     little-endian constants: 0xb34f0000 (DDRC) and 0xb3012000 (DDRC_APB).
     MIPS `lui` + `ori` pairs load these before `sw`.
  2. Dump surrounding bytes so we can see what values are stored.
  3. Also search for literals matching our halley5 reference values — if
     Anker uses the same, great; if not, we'll see the delta.

Also prints a plain hexdump of regions that look interesting.

Usage:
    ddr_extract.py <spl.bin>
"""
import sys, struct, pathlib

HALLEY5 = {
    "DDRC_CFG":        0x2a002a29,
    "DDRC_CTRL":       0x0000b092,
    "DDRC_DLMR":       0x00000006,
    "DDRC_DDLP":       0x00000000,
    "DDRC_MMAP0":      0x000020f8,
    "DDRC_MMAP1":      0x00002800,
    "DDRC_REFCNT":     0x40b60083,
    "DDRC_TIMING1":    0x06110c06,
    "DDRC_TIMING2":    0x0a10060c,
    "DDRC_TIMING3":    0x030e0410,
    "DDRC_TIMING4":    0x26302008,
    "DDRC_TIMING5":    0x1b0c0066,
    "DDRC_AUTOSR_CNT": 0x31000101,
    "DDRC_CGUC0":      0x11111111,
    "DDRC_CGUC1":      0x00000113,
    "DDRP_MEMCFG":     0x00000012,
    "DDRP_CL":         0x0000000c,
    "DDRP_CWL":        0x00000006,
    "DDR_MR0":         0x00000000,
    "DDR_MR1":         0x00000143,
    "DDR_MR2":         0x0000021a,
    "DDR_MR3":         0x00000302,
    "DDR_MR10":        0x00000aab,
    "DDR_MR11":        0x00000b02,
    "DDR_MR63":        0x00003ffc,
    "DDR_CHIP_0_SIZE": 134217728,
}

INTERESTING_ADDRS = {
    "DDRC_BASE":       0xb34f0000,
    "DDRC_APB_BASE":   0xb3012000,
    "CPM_CPCCR":       0xb0000000,
    "CPM_LCR":         0xb0000004,
    "CPM_CLKGR0":      0xb0000020,
    "CPM_CLKGR1":      0xb0000028,
    "CPM_MESTSEL":     0xb00000ec,
    "CPM_MSC0CDR":     0xb0000068,
    "CPM_DRCG":        0xb00000d0,
    "MSC0_BASE":       0xb3450000,
}


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    data = pathlib.Path(sys.argv[1]).read_bytes()
    print(f"[info] {sys.argv[1]}: {len(data)} bytes")

    # Scan all 32-bit LE words, find matches to known register addrs and
    # halley5 reference values.
    hits_addrs = {}
    hits_vals  = {}
    for off in range(0, len(data) - 3):
        v = struct.unpack("<I", data[off:off+4])[0]
        if v in INTERESTING_ADDRS.values():
            hits_addrs.setdefault(v, []).append(off)
        for name, ref in HALLEY5.items():
            if v == ref and ref != 0:
                hits_vals.setdefault(name, []).append((off, ref))

    print("\n=== MIPS address constants embedded in binary ===")
    for v, offs in sorted(hits_addrs.items(), key=lambda kv: kv[0]):
        name = next((k for k, a in INTERESTING_ADDRS.items() if a == v), "?")
        print(f"  {v:#010x} ({name}): {len(offs)} refs, first offsets: {offs[:5]}")

    print("\n=== halley5-reference DDR values seen in binary ===")
    for name, matches in sorted(hits_vals.items()):
        print(f"  {name:<20s} ref={HALLEY5[name]:#010x}  count={len(matches)}  offs={[o for o,_ in matches[:3]]}")

    # Look for MIPS 'lui' + 'ori' + 'sw' sequences loading DDRC addresses.
    # MIPS encoding:
    #   lui    rd, imm16        : opcode 0x0f, rs=0, rt=rd, imm=hi16
    #   ori    rt, rs, imm16    : opcode 0x0d, rs=rs, rt=rt, imm=lo16
    #   sw     rt, imm16(rs)    : opcode 0x2b, rs=base, rt=data, imm=offset
    # MIPS word endian depends on binary — ELF little-endian reads these as
    # separate 32-bit words at offsets.
    print("\n=== lui + ori targeting DDRC regions (0xb34f or 0xb301) ===")
    hi_targets = {0xb34f, 0xb301, 0xb345, 0xb000}  # DDRC, DDRC_APB, MSC0, CPM
    for off in range(0, len(data) - 7, 4):
        instr = struct.unpack("<I", data[off:off+4])[0]
        opcode = (instr >> 26) & 0x3f
        if opcode == 0x0f:  # lui
            rd  = (instr >> 16) & 0x1f
            imm = instr & 0xffff
            if imm in hi_targets:
                # Check if next instruction is `ori rd, rd, X`
                if off + 7 < len(data):
                    nxt = struct.unpack("<I", data[off+4:off+8])[0]
                    nop = (nxt >> 26) & 0x3f
                    nrs = (nxt >> 21) & 0x1f
                    nrt = (nxt >> 16) & 0x1f
                    nim = nxt & 0xffff
                    if nop == 0x0d and nrs == rd and nrt == rd:
                        full = (imm << 16) | nim
                        name = next((k for k, a in INTERESTING_ADDRS.items() if a == (imm<<16)), None)
                        print(f"  off {off:#06x}: lui r{rd},{imm:#06x} ; ori r{rd},r{rd},{nim:#06x}  "
                              f"=> {full:#010x}  {'[' + name + ']' if name else ''}")


if __name__ == "__main__":
    main()
