#!/usr/bin/env python3
"""Cross-check the decoded G28 homing values against every independent source.

Each fact the port's homing relies on is checked against what is available:
  - the captured G28 transcripts (firmware/reference/captures/marlin/),
  - the printer's own M503 report (same folder, m503.txt),
  - Anker's GPL pins file (work/anker-stock, from scripts/setup.sh),
  - the stock V3.1.25 binary: the decoded instruction must hold the value
    (only where the private research repo is present; skipped otherwise).

Usage: re/check_homing.py [--binary PATH]   (exit 1 on any mismatch)
Read: re/notes.md, "G28 (state command 4)".
"""
import argparse
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MARLIN = os.path.dirname(HERE)
CAPTURES = os.path.join(MARLIN, '..', 'firmware', 'reference', 'captures', 'marlin')
GPL_PINS = os.path.join(MARLIN, 'work', 'anker-stock', 'Marlin', 'src', 'pins', 'stm32f4',
                        'ANKER-5X', 'pins_ANKER_V8111_V0_4.h')
# Stock V3.1.25 app image (boot2 + Marlin), decrypted from Anker's OTA package
# (firmware/reference/captures-manifest.md); not distributed. Set M5_STOCK_BIN,
# or M5_RESEARCH (default ~/m5-research), or pass --binary.
RESEARCH = os.environ.get('M5_RESEARCH') or os.path.expanduser('~/m5-research')
DEFAULT_BINARY = os.environ.get('M5_STOCK_BIN') or os.path.join(
    RESEARCH, 'decrypted-firmware', 'zip-contents', 'upgrade_tmp', 'boost', 'v3.1.25', 'boost_firmware.bin')
BIN_BASE = 0x0800C000

# Captures that hold a complete G28 (each from a separate run).
TRANSCRIPTS = ['motion_check_2026-12-11.txt', 'probe_z_final.txt']

failures = []


def check(name, ok, detail):
    print(('ok    ' if ok else 'FAIL  ') + name + (': ' + detail if detail else ''))
    if not ok:
        failures.append(name)


def skip(name, why):
    print('skip  ' + name + ': ' + why)


def read(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read()


def g28_lines(text):
    """The lines a G28 printed, from its command to the closing 'ok'."""
    out, inside = [], False
    for raw in text.splitlines():
        line = re.sub(r'^\s*[0-9.]+\s{2,}', '', raw).strip()   # timestamped captures
        if re.search(r'(>>> .*: G28$|=== @G28\*)', raw):
            inside = True
            continue
        if not inside:
            continue
        if line.startswith('=== @') or '>>>' in raw and 'M2021' not in raw:
            break
        out.append(line)
    return out


def ints(line, prefix):
    m = re.search(re.escape(prefix) + r'([-0-9 ]+)', line)
    return [int(x) for x in m.group(1).split()] if m else None


def thumb_mov_imm(binary, addr):
    """Value of a Thumb-2 MOV.W / MOVW / MOVS immediate at addr, or None."""
    o = addr - BIN_BASE
    hw1, hw2 = struct.unpack_from('<HH', binary, o)
    if hw1 >> 11 == 0b00100:                                  # MOVS Rd, #imm8
        return hw1 & 0xFF
    i, imm3, imm8 = (hw1 >> 10) & 1, (hw2 >> 12) & 7, hw2 & 0xFF
    if hw1 & 0xFBF0 == 0xF240:                                # MOVW Rd, #imm16
        return ((hw1 & 0xF) << 12) | (i << 11) | (imm3 << 8) | imm8
    if hw1 & 0xFBEF == 0xF04F:                                # MOV.W Rd, #const
        imm12 = (i << 11) | (imm3 << 8) | imm8
        if imm12 >> 10 == 0:
            return [imm8, imm8 * 0x00010001, imm8 * 0x01000100, imm8 * 0x01010101][(imm12 >> 8) & 3]
        val, rot = 0x80 | (imm12 & 0x7F), imm12 >> 7
        return ((val >> rot) | (val << (32 - rot))) & 0xFFFFFFFF
    return None


def ram_init(binary):
    """V3.1.25's start-up RAM (0x20000000..0x2000c1b0), decompressed from the
    image the way the Keil start-up code does (0x080401c4, table at 0x0806a880)."""
    src, n, out = 0x0806a9f8 - BIN_BASE, 0xc1b0, bytearray()
    while len(out) < n:
        t = binary[src]; src += 1
        lit = t & 7 or binary[src]; src += 0 if t & 7 else 1
        ml = t >> 4 or binary[src]; src += 0 if t >> 4 else 1
        out += binary[src:src + lit - 1]; src += lit - 1
        if t & 8:
            p = len(out) - binary[src]; src += 1
            for _ in range(ml + 2):
                out.append(out[p]); p += 1
        else:
            out += bytes(ml)
    return bytes(out[:n]), src + BIN_BASE


def tmc_ma(ma):
    """The current a TMC2209 reports back for a requested RMS current (as the
    transcripts show): the 32-step CS scale, 0.11 ohm sense, 0.325 V full scale."""
    vsense = 0 if ma > 1100 else 1      # high-sensitivity range below ~1.1 A
    vfs = 0.325 if vsense == 0 else 0.180
    cs = int(32.0 * 1.41421 * ma / 1000.0 * (0.11 + 0.02) / vfs - 1)
    cs = max(0, min(31, cs))
    return int((cs + 1) / 32.0 * vfs / (0.11 + 0.02) / 1.41421 * 1000)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--binary', default=DEFAULT_BINARY)
    args = ap.parse_args()

    runs = {t: g28_lines(read(os.path.join(CAPTURES, t))) for t in TRANSCRIPTS}
    m503 = read(os.path.join(CAPTURES, 'm503.txt'))
    gpl = read(GPL_PINS) if os.path.exists(GPL_PINS) else None
    binary = open(args.binary, 'rb').read() if os.path.exists(args.binary) else None

    def first(prefix, run):
        return next((ints(l, prefix) for l in runs[run] if l.startswith(prefix)), None)

    def all_lines(prefix, run):
        return [ints(l, prefix) for l in runs[run] if l.startswith(prefix)]

    # Homing currents: X 700 mA, Y 900 mA (save_current, 0x080561c0)
    for run in runs:
        saved = first('echo: save_hominng_current=', run)
        check(f'homing currents reported ({run})', saved is not None and saved[:2] == [tmc_ma(700), tmc_ma(900)],
              f'{saved} vs X {tmc_ma(700)}, Y {tmc_ma(900)} for 700/900 mA')
    if binary:
        for addr, want, what in [(0x080561e0, 700, 'X homing current'), (0x0805620a, 900, 'Y homing current')]:
            got = thumb_mov_imm(binary, addr)
            check(f'{what} in the binary at {addr:#010x}', got == want, f'{got} vs {want}')
    else:
        skip('homing currents in the binary', 'research repo not present')

    # Running currents: M906 X800 Y1600 Z800, restored after homing
    m = re.search(r'M906 X(\d+) Y(\d+) Z(\d+)', m503)
    run_ma = [int(x) for x in m.groups()] if m else None
    for run in runs:
        restored = all_lines('echo: restore_hominng_current=', run)
        final = restored[-1] if restored else None
        want = [tmc_ma(run_ma[0]), tmc_ma(run_ma[1]), tmc_ma(run_ma[2]), tmc_ma(run_ma[2])] if run_ma else None
        check(f'running currents restored ({run})', final == want, f'{final} vs M906 {run_ma} -> {want}')

    # Stall thresholds: M914 X80 Y80 Z105, printed as homing_threshold=
    m = re.search(r'M914 X(\d+) Y(\d+) Z(\d+)', m503)
    sg = [int(x) for x in m.groups()] if m else None
    for run in runs:
        th = first('echo: homing_threshold=', run)
        check(f'stall thresholds ({run})', th is not None and sg is not None and th[:4] == [sg[0], sg[1], sg[2], sg[2]],
              f'{th[:4] if th else None} vs M914 {sg}')

    # TCOOLTHRS while homing: X 500, Y 520, Z and Z2 2000 (start_sensorless)
    for run in runs:
        starts = all_lines('echo: start-sensorless=', run)
        x = [s for s in starts if s[0] and not s[1]]
        y = [s for s in starts if s[1] and not s[0]]
        z = [s for s in starts if s[2] or s[3]]
        ok = bool(x and y and z) and all(s == [500, 0, 0, 0] for s in x) and \
            all(s == [0, 520, 0, 0] for s in y) and all(s == [0, 0, 2000, 2000] for s in z)
        check(f'TCOOLTHRS while homing ({run})', ok, f'X {x[:1]} Y {y[:1]} Z {z[:1]}')

    # Stepping modes: X and Y run in SpreadCycle (M569 lists only Z), StealthChop while homing
    check('X/Y run in SpreadCycle normally (M503)', re.search(r'M569 S1\s+Z\b', m503) is not None and
          re.search(r'M569 S1 X', m503) is None, 'M569 S1 lists Z only')
    for run in runs:
        modes = [first('echo: set_stepping_mode=', run)] + all_lines('echo: restore_stepping_mode=', run)
        check(f'StealthChop while homing, restored per axis ({run})',
              modes == [[1, 1, 1, 1], [0, 1, 1, 1], [0, 0, 1, 1], [0, 0, 1, 1]], str(modes))

    # Travel check after X and Y: within 15 mm of the expected stop
    for run in runs:
        axes = [re.findall(r'axis: (\d)======pos: ([-0-9.]+), threshold: ([-0-9.]+)', l) for l in runs[run]]
        axes = [a[0] for a in axes if a]
        ok = len(axes) == 2 and axes[0][0] == '0' and float(axes[0][2]) == -15 and \
            axes[1][0] == '1' and float(axes[1][2]) == 15 and \
            all(abs(float(p)) <= abs(float(t)) for _, p, t in axes)
        check(f'X/Y travel checks ({run})', ok, str(axes))

    # Per-axis homing tables (home_axis 0x080449c0): feed, direction, back-off, length
    AXIS = {'feed_mm_min': [2100.0, 2100.0, 600.0], 'dir': [-1, 1, -1],
            'backoff': [10.0, 10.0, 6.0], 'length': [236.0, 253.0, 250.0]}
    if binary:
        def floats(addr, n):
            return list(struct.unpack_from('<%df' % n, binary, addr - BIN_BASE))
        check('binary: homing feed X/Y/Z (0x08066960)', floats(0x08066960, 3) == AXIS['feed_mm_min'],
              str(floats(0x08066960, 3)))
        check('binary: homing direction X/Y/Z (0x08044ccc)',
              list(struct.unpack_from('<3b', binary, 0x08044ccc - BIN_BASE)) == AXIS['dir'], '')
        check('binary: back-off X/Y/Z (0x08044cd0)', floats(0x08044cd0, 3) == AXIS['backoff'],
              str(floats(0x08044cd0, 3)))
        check('binary: axis length X/Y/Z (0x08044cdc)', floats(0x08044cdc, 3) == AXIS['length'],
              str(floats(0x08044cdc, 3)))
        check('binary: wipe before probing from 165 C (0x08058318)', floats(0x08058318, 1) == [165.0], '')
        check('binary: probe pass XY 117/117, alternative 50/237, travel 375 (0x0804fb38)',
              floats(0x0804fb38, 3) == [117.0, 50.0, 237.0] and floats(0x0804fb48, 1) == [375.0],
              str(floats(0x0804fb38, 3) + floats(0x0804fb48, 1)))
        check('binary: touches agree within 0.05 mm (0x0805007c), zero band 0.01 (0x08050074/78)',
              [round(x, 4) for x in floats(0x08050074, 3)] == [-0.01, 0.01, 0.05], '')
        check('binary: 5 touches before giving up (0x0804ffe8)', thumb_mov_imm(binary, 0x0804ffe8) == 5, '')
        check('binary: shake moves clamped to X 235, Y 248, at 150 mm/s (0x0804f338)',
              floats(0x0804f338, 3) == [235.0, 248.0, 150.0], str(floats(0x0804f338, 3)))
        ram, end = ram_init(binary)
        check('binary: start-up data decompresses to the next table region (0x0806ad28)', end <= 0x0806ad28, hex(end))
        xy_feed = struct.unpack_from('<f', ram, 0x2000c15c - 0x20000000)[0]
        check('binary: probe pass XY feed 250 mm/s at start-up (0x2000c15c) and as G29 default (0x080590dc / 60)',
              xy_feed == 250.0 and floats(0x080590dc, 1) == [15000.0], f'{xy_feed}, {floats(0x080590dc, 1)}')
    else:
        skip('per-axis homing tables in the binary', 'research repo not present')
    for run in runs:
        axes = [re.findall(r'axis: (\d)======pos: ([-0-9.]+), threshold: ([-0-9.]+)', l) for l in runs[run]]
        axes = [a[0] for a in axes if a]
        ok = len(axes) == 2 and all(
            abs(float(p) - AXIS['dir'][int(a)] * AXIS['backoff'][int(a)]) < 0.1 and
            float(t) == AXIS['dir'][int(a)] * AXIS['backoff'][int(a)] * 1.5 for a, p, t in axes)
        check(f'travel check = back-off, threshold = 1.5 x back-off ({run})', ok, str(axes))
        z_first = [float(l.split()[2]) for l in runs[run] if l.startswith('echo: at_home=')]
        check(f'Z first at_home is the 6 mm back-off ({run})', bool(z_first) and abs(z_first[0] + 6) < 0.1,
              str(z_first[:1]))
        mid = [l for l in runs[run] if re.match(r'X:1\.00 Y:248\.00 Z:6\.0', l)]
        check(f'after Z: X1 Y248 (Y clamped), Z raised 6 mm ({run})', bool(mid), mid[0] if mid else 'not found')

    # Dual-Z stall: the first motor locks alone (live 4 or 8, locks 1 or 2); the second
    # stops Z, clears the locks (live 12, locks 0), after Z-STOPDDD! and ' trigger!!'
    for run in runs:
        seq = [l for l in runs[run] if l.startswith('echo: endstop-hit') or l in ('Z-STOPDDD!', 'trigger!!')]
        last = max((i for i, l in enumerate(seq) if l.startswith('echo: endstop-hit')), default=-1)
        seq = seq[:last + 1]   # the probe pass's Z-STOPDDD! lines come later
        groups, ok = [seq[i:i + 4] for i in range(0, len(seq), 4)], len(seq) == 8
        for g in groups if ok else []:
            first, second = ints(g[0], g[0][:20]), ints(g[3], g[3][:20])
            ok &= g[1:3] == ['Z-STOPDDD!', 'trigger!!'] and g[0][18] != g[3][18]
            ok &= (first == [8, 2] if g[0][18] == '2' else first == [4, 1]) and second == [12, 0]
        check(f'dual-Z stall order and flags, both passes ({run})', ok, ' | '.join(seq))

    # Probe pass: the recorded touch agreed with the first within 0.05 mm
    for run in runs:
        tries = [re.search(r'Probe Z at:([-0-9.]+) diff:([-0-9.]+)', l) for l in runs[run] if 'Z homing try:' in l]
        first = [float(l.split('=')[1]) for l in runs[run] if l.startswith('echo: Z homing first=')]
        ok = bool(tries and first) and all(t and abs(float(t.group(2))) < 0.05 for t in tries) and \
            abs(first[0] - float(tries[0].group(1)) - float(tries[0].group(2))) < 0.011
        check(f'probe touches agree within 0.05 mm, diff = first - this ({run})', ok,
              f'first {first[:1]} tries {[t.groups() for t in tries if t]}')

    # Probe speed (binary: 1 mm/s descents) against stock's own printed timings
    def seconds_for(dist, feed, accel=100.0):
        t_acc = feed / accel
        d_acc = feed * t_acc            # accelerate and decelerate
        return 2 * t_acc + (dist - d_acc) / feed if dist > d_acc else 2 * (dist / accel) ** 0.5
    for run in runs:
        tries = [re.search(r'diff:([-0-9.]+) [-0-9.]+ (\d+)$', l) for l in runs[run] if 'Z homing try:' in l]
        first = [float(l.split('=')[1]) for l in runs[run] if l.startswith('echo: Z homing first=')]
        if tries and tries[0] and first:
            # The printed time restarts with each helper call (0x20018eec), so it covers
            # the descent only: 2 mm back down plus the diff, at 1 mm/s, plus the probe's
            # trigger confirmation over the nozzle-board link (up to 0.3 s).
            want_ms = seconds_for(2.0 + abs(float(tries[0].group(1))), 1.0) * 1000
            got_ms = int(tries[0].group(2))
            check(f'second descent at 1 mm/s matches stock\'s printed time ({run})',
                  0 <= got_ms - want_ms <= 300,
                  f'stock {got_ms} ms, 1 mm/s predicts {want_ms:.0f} ms + {got_ms - want_ms:.0f} ms confirmation'
                  f' (2 mm/s would be {seconds_for(2.0 + abs(float(tries[0].group(1))), 2.0) * 1000:.0f} ms)')
            check(f'first touch: {abs(first[0])} mm at 1 mm/s fits the time stock took ({run})',
                  seconds_for(abs(first[0]), 1.0) <= 4.2, f'{seconds_for(abs(first[0]), 1.0):.2f} s')
        else:
            check(f'probe timing lines present ({run})', False, 'missing')

    # Safe Z homing point and final height (GPL pins file)
    if gpl:
        xp = re.search(r'(?m)^\s*#define ANKER_Z_SAFE_HOMING_X_POINT\s+(\S+)', gpl)
        yp = re.search(r'(?m)^\s*#define ANKER_Z_SAFE_HOMING_Y_POINT\s+(\S+)', gpl)
        zh = re.search(r'(?m)^\s*#define ANKER_Z_AFTER_HOMING\s+(\S+)', gpl)
        check('GPL: final Z after homing 2 mm', zh and float(zh.group(1)) == 2, zh.group(1) if zh else None)
        check('GPL: safe Z homing point X50 Y237', xp and yp and (xp.group(1), yp.group(1)) == ('50', '237'),
              f'{xp.group(1) if xp else None} {yp.group(1) if yp else None}')
    else:
        skip('GPL pins file', 'work/anker-stock not set up (scripts/setup.sh)')
    for run in runs:
        pos = [l for l in runs[run] if l.startswith('X:117.00 Y:117.00 Z:2.00')]
        check(f'homing ends at X117 Y117 Z2 ({run})', bool(pos), pos[0] if pos else 'not found')

    # Every transcript format exists in the stock binary
    if binary:
        for fmt in [b'echo: save_hominng_current=%d %d %d %d', b'echo: restore_hominng_current=%d %d %d %d',
                    b'echo: set_stepping_mode=%d %d %d %d', b'echo: restore_stepping_mode=%d %d %d %d',
                    b'echo: start-sensorless=%d %d %d %d', b'echo: end-sensorless=%d %d %d %d',
                    b'echo: homing_threshold=%d %d %d %d', b'======axis: %d======pos: %f, threshold: %f=======',
                    b'echo: endstop-hitZ1=%d %d', b'echo: endstop-hitZ2=%d %d', b'echo: at_home= %3.4f %3.4f %3.4f %3.4f',
                    b'echo: z1_align=%3.2f %3.2f', b'echo: z2_align=%3.2f %3.2f', b'probe_start',
                    b'echo: Z homing first=%3.2f', b'Z homing try:%d Probe Z at:%3.2f diff:%3.2f %3.2f %d']:
            check(f'format in the binary: {fmt.decode()[:40]}', fmt in binary, '')
    else:
        skip('transcript formats in the binary', 'research repo not present')

    # The port's own settings must carry the decoded values (config/m5-settings.txt)
    settings_path = os.path.join(MARLIN, 'config', 'm5-settings.txt')
    settings = {}
    for raw in (read(settings_path) if os.path.exists(settings_path) else '').splitlines():
        m = re.match(r'^(?:base|adv)\s+(?:all\s+|new\s+)?(\w+)\s*=\s*(.+?)\s*(?:#.*)?$', raw)
        if m:
            settings[m.group(1)] = re.sub(r'\s+', '', m.group(2))
    want_settings = {
        'HOMING_FEEDRATE_MM_M': '{(35*60),(35*60),(10*60)}',     # 0x08066960: 2100, 2100, 600 mm/min
        'HOMING_BUMP_MM': '{10,10,6}',                          # 0x08044cd0: back-off
        'HOMING_BUMP_DIVISOR': '{1,1,1}',                       # second pass at the same feed
        'X_STALL_CURRENT': '700', 'Y_STALL_CURRENT': '900',     # save_current 0x080561c0
        'Z_STALL_CURRENT': '800', 'Z2_STALL_CURRENT': '800',    # Z not changed (transcripts: 795)
        'ANKER_Z_STALL_SENSITIVITY': '105', 'ANKER_Z2_STALL_SENSITIVITY': '105',   # M914 Z105
        'X_STALL_SENSITIVITY': '80', 'Y_STALL_SENSITIVITY': '80',
        'X_HYBRID_HOMING_THRESHOLD': '251', 'Y_HYBRID_HOMING_THRESHOLD': '251',
        'Z_AFTER_HOMING': '2',                                  # step 13: Z to at least 2 mm
        'Z_PROBE_FEEDRATE_FAST': '60', 'Z_PROBE_FEEDRATE_SLOW': '60',   # 1 mm/s
        'Y_MAX_POS': '(Y_BED_SIZE+13)', 'X_MIN_POS': '-1', 'Y_MIN_POS': '-5',
    }
    slow = settings.get('Z_PROBE_FEEDRATE_SLOW')
    if slow == 'Z_PROBE_FEEDRATE_FAST':
        settings['Z_PROBE_FEEDRATE_SLOW'] = settings.get('Z_PROBE_FEEDRATE_FAST')
    if not os.path.exists(settings_path):
        skip('port settings', 'config/m5-settings.txt not present (the port lives in custom-firmware)')
        want_settings = {}
    for name, want in want_settings.items():
        got = settings.get(name)
        check(f'port setting {name}', got == want, f'{got} (decoded: {want})')

    print(f'\n{len(failures)} mismatch(es)')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
