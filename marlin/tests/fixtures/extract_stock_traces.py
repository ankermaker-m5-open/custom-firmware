#!/usr/bin/env python3
"""Extract stock temperature-watch lines from a decrypted maker_app log.

Usage: extract_stock_traces.py MAKER_APP_LOG > temp_watch_lines.txt
(the output lives in firmware/reference/captures/marlin/temp_watch_lines.txt)

The log is the printer's own record of what the stock Marlin (V3.1.25) sent
on the link (decrypted with firmware/scripts/decrypt_maker_app_log.py). Only
temperature-watch lines are kept, so the output carries no device
identifiers:
  == cooling   the hotend "err_count" lines, once a second while it cools
               through 80 C with no target; one section per run (a new base
               temperature starts a run)
  == heatup    the slide-window, shock and runaway-state lines of a heat-up
"""
import re
import sys

COOL = re.compile(r'<[-:=] (=============hotend: err_count: \d+, cur_temp: [0-9.]+, '
                  r'target_temp: [0-9.]+, base_temp: ([0-9.]+))$')
HEAT = re.compile(r'<[-:=] ((?:echo: hotendtemp count .*)|(?:=+hotend: shock start: .*)|'
                  r'(?:=+enter (?:prestable|stable) state))$')

runs, heat, base = [], [], None
for raw in open(sys.argv[1], encoding='utf-8', errors='replace'):
    if 'urc_handler_entry' not in raw:
        continue
    line = raw.rstrip('\n')
    m = COOL.search(line)
    if m:
        if m.group(2) != base:
            base = m.group(2)
            runs.append([])
        runs[-1].append(m.group(1))
        continue
    m = HEAT.search(line)
    if m:
        heat.append(m.group(1))

print('# Stock V3.1.25 temperature-watch lines, from the printer\'s own maker_app log')
print('# (decrypted 2026-12-08), by marlin/tests/fixtures/extract_stock_traces.py.')
print('# Read by marlin/tests/temp_watch_test.cpp and tests/fakes (the simulator).')
for run in runs:
    print('== cooling')
    print('\n'.join(run))
print('== heatup')
print('\n'.join(heat))
