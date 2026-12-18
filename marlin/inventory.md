# Inventory of Anker's changes

Every change in Anker's GPL source (v3.0.75) relative to its upstream base
`2e9f819d5`, and what the port to Marlin 2.1.3 does with it. Behaviour that
differs on the printer (v3.1.25) is recorded too; the printer wins.

Status: ⚪ not started · 🟡 in progress · 🟢 ported and tested · ➖ not needed (reason given)

## 1. Settings

`scripts/config_defines.py` lists 119 changed settings in `Configuration.h` and
89 in `Configuration_adv.h`. Each one is mapped to its 2.1.3 name and value in
`config/settings.md`, with the printer's `M503` value where it differs.

## 2. Files Anker added

| File | Lines | What it does | Port | Status |
|---|---|---|---|---|
| `src/feature/anker/anker_align.cpp` | 230 | | dual-Z alignment: G36 and the stored Z1/Z2 corrections G28 applies | `feature/anker/align_core.*` (host-tested) + `anker_align.*` (`ANKER_ANLIGN`), V3.1.25's G36 (`re/notes.md`, "G36") | 🟡 stored values, settings, `M503`, G28 hand-off and `L`/`F`/`A`/`B`/`S`/`T` done; the auto-align waits for the probe-at-point (§5 item 5) |
| `src/feature/anker/anker_align.h` | 40 | | (header) | as above | 🟡 |
| `src/feature/anker/anker_homing.cpp` | 188 | | | | ⚪ |
| `src/feature/anker/anker_homing.h` | 54 | | | | ⚪ |
| `src/feature/anker/anker_log_debug.cpp` | 43 | | | | ⚪ |
| `src/feature/anker/anker_log_debug.h` | 8 | | | | ⚪ |
| `src/feature/anker/anker_m_cmdbuf.cpp` | 61 | | priority-command buffer | folded into `feature/anker/host_link.*` | 🟢 |
| `src/feature/anker/anker_m_cmdbuf.h` | 30 | | (header) | as above | 🟢 |
| `src/feature/anker/anker_nozzle_board.cpp` | 874 | | old (STM8S) nozzle board link on UART4: threshold, M3001-M3005, heartbeat | `feature/anker/nozzle_link.*` (host-tested) + `nozzle_board.*`, with the V3.1.25 changes | 🟢 old board; see §5 item 2 for what is left |
| `src/feature/anker/anker_nozzle_board.h` | 118 | | (header) | as above | 🟢 |
| `src/feature/anker/anker_pause.cpp` | 476 | | M2022-M2025 pause, resume, stop, clear | `feature/anker/anker_pause.*`, rewritten for 2.1.3 with V3.1.25 park/return sequences (re/notes.md); M2025's warning names the running state command | 🟡 pause/stop done, stop checked on the host build (conformance) since 2026-12-12; homing abort on stop open |
| `src/feature/anker/anker_pause.h` | 138 | | (header) | as above | 🟡 |
| `src/feature/anker/anker_probe.cpp` | 638 | | | | ⚪ |
| `src/feature/anker/anker_probe.h` | 37 | | | | ⚪ |
| `src/feature/anker/anker_z_offset.cpp` | 139 | | | | ⚪ |
| `src/feature/anker/anker_z_offset.h` | 80 | | | | ⚪ |
| `src/feature/anker/anker_z_sensorless.cpp` | 70 | | | | ⚪ |
| `src/feature/anker/anker_z_sensorless.h` | 36 | | | | ⚪ |
| `src/feature/anker/board_configure.cpp` | 85 | | | | ⚪ |
| `src/feature/anker/board_configure.h` | 21 | | | | ⚪ |
| `src/feature/anker/handshake.cpp` | 83 | | | | ⚪ |
| `src/feature/anker/handshake.h` | 16 | | | | ⚪ |
| `src/feature/anker/sys.cpp` | 145 | | | | ⚪ |
| `src/feature/anker/sys.h` | 122 | | | | ⚪ |
| `src/feature/interactive/gcp.c` | 67 | | | | ⚪ |
| `src/feature/interactive/gcp.h` | 54 | | | | ⚪ |
| `src/feature/interactive/gcp_parser.c` | 142 | | | | ⚪ |
| `src/feature/interactive/gcp_parser.h` | 50 | | | | ⚪ |
| `src/feature/interactive/M3011_3100.cpp` | 146 | | | | ⚪ |
| `src/feature/interactive/oci.cpp` | 202 | | board revision strap (PC6) and OCI latch clear (PD10) at start-up; bed MOSFET check (PE15) on revision 1 | revision and latch: `feature/anker/temp_watch.*` (`board_select`), as V3.1.25 | 🟡 MOSFET check open: it runs only in the new-nozzle-board path (item 2) |
| `src/feature/interactive/oci.h` | 24 | | (header) | as above | 🟡 |
| `src/feature/interactive/protocol.h` | 47 | | | | ⚪ |
| `src/feature/interactive/soft_timer.c` | 88 | | | | ⚪ |
| `src/feature/interactive/soft_timer.h` | 29 | | | | ⚪ |
| `src/feature/interactive/uart_nozzle_rx.cpp` | 594 | | | | ⚪ |
| `src/feature/interactive/uart_nozzle_rx.h` | 35 | | | | ⚪ |
| `src/feature/interactive/uart_nozzle_tx.cpp` | 273 | | | | ⚪ |
| `src/feature/interactive/uart_nozzle_tx.h` | 134 | | | | ⚪ |
| `src/gcode/anker_gcode/M116.cpp` | 47 | | | | ⚪ |
| `src/gcode/anker_gcode/M1800_M1801.cpp` | 17 | | | | ⚪ |
| `src/gcode/anker_gcode/M2000_M2007.cpp` | 239 | | | | ⚪ |
| `src/gcode/anker_gcode/M2030.cpp` | 82 | | | | ⚪ |
| `src/gcode/anker_gcode/M3001_M3009.cpp` | 564 | | | | ⚪ |
| `src/gcode/anker_gcode/M3030_M3040.cpp` | 159 | | | | ⚪ |
| `src/gcode/anker_gcode/M4200_M4900.cpp` | 259 | | | | ⚪ |
| `src/pins/stm32f4/ANKER-5X/pins_ANKER_V8111_V0_4.h` | 300 | | M5 pin map | `pins/stm32f4/pins_ANKER_V8111_V0_4.h`, same pins; 2.1 names (Z2_STOP_PIN, FAN0_PIN, TMC_SPI_*) | 🟢 |

## 3. Upstream files Anker changed (M5-relevant)

"Changed" counts changed lines; "Marked" counts lines that name an Anker
feature switch. A file with changes but no marks is upstream drift or an
unmarked Anker edit, and is read line by line.

| File | Changed | Marked | In 2.1.3 | What Anker changed | Port | Status |
|---|---|---|---|---|---|---|
| `src/core/boards.h` | 8 | 1 | yes | | BOARD_ANKER_V8111_V0_4 | added (ID 5266) | 🟢 |
| `src/core/serial.h` | 36 | 1 | yes | | | | ⚪ |
| `src/core/serial_hook.h` | 3 | 0 | yes | | | | ⚪ |
| `src/core/types.h` | 2 | 0 | yes | | | | ⚪ |
| `src/feature/bedlevel/abl/abl.cpp` | 32 | 3 | MOVED | `abl_is_valid()`: every mesh point within 2 mm (ANKER_LEVEING) | folded into `bedlevel.cpp` (`anker_mesh_in_range`) | 🟢 |
| `src/feature/bedlevel/abl/abl.h` | 5 | 1 | MOVED | | | | ⚪ |
| `src/feature/bedlevel/bedlevel.cpp` | 27 | 1 | yes | `leveling_is_valid()` adds the 2 mm range check; `L:` debug lines (V3.1.25 prints one `echo:current bed leveling state: ...` line instead, re/notes.md) | range check and the V3.1.25 line in `set_bed_leveling_enabled` (ANKER_LEVEING) | 🟢 |
| `src/feature/bedlevel/ubl/ubl_G29.cpp` | 2 | 0 | yes | | | | ⚪ |
| `src/feature/pause.cpp` | 4 | 0 | yes | | | | ⚪ |
| `src/feature/powerloss.cpp` | 2 | 0 | yes | | | | ⚪ |
| `src/feature/tmc_util.cpp` | 40 | 13 | yes | | | | ⚪ |
| `src/feature/tmc_util.h` | 32 | 11 | yes | | | | ⚪ |
| `src/gcode/bedlevel/abl/G29.cpp` | 129 | 29 | yes | | | | ⚪ |
| `src/gcode/bedlevel/M420.cpp` | 4 | 1 | yes | | | | ⚪ |
| `src/gcode/calibrate/G28.cpp` | 315 | 62 | yes | | | | ⚪ |
| `src/gcode/calibrate/G34_M422.cpp` | 46 | 10 | yes | | | | ⚪ |
| `src/gcode/config/M200-M205.cpp` | 64 | 1 | yes | | | | ⚪ |
| `src/gcode/control/M17_M18_M84.cpp` | 1 | 0 | yes | | | | ⚪ |
| `src/gcode/control/M42.cpp` | 2 | 0 | yes | | | | ⚪ |
| `src/gcode/control/M80_M81.cpp` | 4 | 0 | yes | | | | ⚪ |
| `src/gcode/control/T.cpp` | 5 | 1 | yes | | | | ⚪ |
| `src/gcode/feature/advance/M900.cpp` | 20 | 2 | yes | | | | ⚪ |
| `src/gcode/feature/trinamic/M911-M914.cpp` | 54 | 8 | yes | | | | ⚪ |
| `src/gcode/gcode.cpp` | 216 | 37 | yes | | | | ⚪ |
| `src/gcode/gcode.h` | 99 | 17 | yes | | | | ⚪ |
| `src/gcode/lcd/M0_M1.cpp` | 2 | 0 | yes | | | | ⚪ |
| `src/gcode/motion/G0_G1.cpp` | 33 | 1 | yes | | | | ⚪ |
| `src/gcode/motion/G2_G3.cpp` | 11 | 0 | yes | | | | ⚪ |
| `src/gcode/motion/M290.cpp` | 143 | 5 | yes | | | | ⚪ |
| `src/gcode/parser.cpp` | 23 | 3 | yes | | | | ⚪ |
| `src/gcode/parser.h` | 27 | 3 | yes | | | | ⚪ |
| `src/gcode/queue.cpp` | 417 | 23 | yes | | framing, CRC, +ringbuf, repeat drop, priority list, serial gating | `feature/anker/host_link.*` + 4 hooks in queue.cpp; V3.1.25 rules (re/notes.md), including the state-command rules for priority commands (M420 waits for a running command, reports `is_state_cmd:`, acknowledges itself) | 🟢 conformance passes; unframed lines on the link port use plain Marlin handling (stock adds "M settings:" echoes) |
| `src/gcode/queue.h` | 17 | 2 | yes | | 16-bit queue indexes for BUFSIZE 512 | not needed: BUFSIZE is 200 (V3.1.25), fits 8 bits | ➖ |
| `src/gcode/temp/M104_M109.cpp` | 19 | 1 | yes | | `Deal M104` / `Deal M109`; ignored while a heater fault is latched (V3.1.25) | same, in 2.1.3's M104_M109.cpp | 🟢 conformance (heat-up scenario) |
| `src/gcode/temp/M106_M107.cpp` | 6 | 0 | yes | | | | ⚪ |
| `src/gcode/temp/M140_M190.cpp` | 13 | 1 | yes | | ignored while a heater fault is latched (V3.1.25) | same | 🟢 |
| `src/gcode/units/M82_M83.cpp` | 34 | 4 | yes | | | | ⚪ |
| `src/HAL/STM32/endstop_interrupts.h` | 91 | 1 | yes | | | | ⚪ |
| `src/HAL/STM32/fastio.h` | 2 | 0 | yes | | | | ⚪ |
| `src/HAL/STM32/MarlinSerial.cpp` | 32 | 0 | yes | | cuts the emergency parser hook | EMERGENCY_PARSER off in config instead (same effect) | 🟢 |
| `src/HAL/STM32/timers.cpp` | 2 | 0 | yes | | | | ⚪ |
| `src/inc/Conditionals_LCD.h` | 36 | 0 | MOVED | | | | ⚪ |
| `src/inc/Conditionals_post.h` | 25 | 1 | MOVED | | | | ⚪ |
| `src/inc/MarlinConfigPre.h` | 13 | 3 | yes | | includes ANKER_Config.h and the DVT configuration | switches moved into Configuration_adv.h (config/m5-settings.txt) | 🟢 |
| `src/inc/SanityCheck.h` | 41 | 5 | yes | | | | 🟡 Anker commented checks out; the port narrows each one instead: BLOCK_BUFFER_SIZE > 64 with ANKER_MULTIORDER_PACK; Z_MULTI_ENDSTOPS + probe homing with WS1_HOMING_5X (needs item 4); a pull-down instead of a pull-up on a TMC2209/2240 DIAG pin (X MIN, Y MAX). Not needed in 2.1.3: PULLDOWN availability, X_MAX inverting, EJERK (junction deviation is on). ENDSTOP_NOISE_THRESHOLD is off on the M5, so that change is not needed either |
| `src/inc/Version.h` | 8 | 0 | yes | | | | ⚪ |
| `src/MarlinCore.cpp` | 176 | 49 | yes | | | | ⚪ |
| `src/module/endstops.cpp` | 100 | 22 | yes | | | | ⚪ |
| `src/module/endstops.h` | 10 | 2 | yes | | | | ⚪ |
| `src/module/motion.cpp` | 790 | 105 | yes | | | | ⚪ |
| `src/module/motion.h` | 26 | 6 | yes | | | | ⚪ |
| `src/module/planner.cpp` | 232 | 18 | yes | | | | ⚪ |
| `src/module/planner.h` | 100 | 8 | yes | | | | ⚪ |
| `src/module/probe.cpp` | 349 | 45 | yes | | | | ⚪ |
| `src/module/probe.h` | 24 | 9 | yes | | | | ⚪ |
| `src/module/settings.cpp` | 238 | 63 | yes | | | | ⚪ |
| `src/module/settings.h` | 10 | 1 | yes | | | | ⚪ |
| `src/module/stepper/trinamic.cpp` | 11 | 6 | yes | | | | ⚪ |
| `src/module/stepper.cpp` | 732 | 32 | yes | | | | ⚪ |
| `src/module/stepper.h` | 150 | 10 | yes | | | | ⚪ |
| `src/module/temperature.cpp` | 1173 | 19 | yes | | ANKER_TEMP_WATCH safety layer, error counters, runaway "prestable" state, ADC filter, PB12 | V3.1.25's layer (re/notes.md) in `feature/anker/temp_watch_core.*` (host-tested against the printer's log) + `temp_watch.*`; hooks in task(), the target setters and init(); Marlin's own hotend/bed checks off while it runs; OVERSAMPLENR 8 | 🟢 host tests, simulator and conformance; ADC filter deliberately not ported |
| `src/module/temperature.h` | 116 | 13 | yes | | (declarations) | hooks in setTargetHotend / setTargetBed | 🟢 |
| `src/module/thermistor/thermistor_1.h` | 103 | 0 | yes | | bed thermistor table | board-only table in 2.1.3 thermistor_1.h; identical to V3.1.25 (checked in the binary) | 🟢 |
| `src/module/thermistor/thermistor_5.h` | 39 | 0 | yes | | hotend thermistor table (M5 NTC) | board-only table in 2.1.3 thermistor_5.h; V3.1.25 adds { OV(17), 310 } (checked in the binary) | 🟢 |
| `src/pins/pins.h` | 10 | 2 | yes | | board include | added | 🟢 |
| `src/sd/cardreader.h` | 6 | 0 | yes | | | | ⚪ |
| `Version.h` | 4 | 0 | yes | | | | ⚪ |
| `platformio.ini` | 23 | 1 | yes | | | | ⚪ |

## 4. Upstream files Anker changed that the M5 never compiles

Other boards' pin files, Marlin's own LCD user interfaces (the M5's screen is
driven by the Linux board) and language tables. The changes are upstream
drift between Anker's base and their fork date, or edits for hardware the M5
does not have.

| File | Changed | Marked | In 2.1.3 | Status |
|---|---|---|---|---|
| `src/core/multi_language.h` | 13 | 0 | yes | ➖ |
| `src/lcd/e3v2/creality/dwin.cpp` | 26 | 0 | MOVED | ➖ |
| `src/lcd/extui/dgus/mks/DGUSDisplayDef.cpp` | 2 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/bioprinter/confirm_home_e.cpp` | 2 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/bioprinter/confirm_home_xyz.cpp` | 2 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/bioprinter/main_menu.cpp` | 4 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/bioprinter/status_screen.cpp` | 2 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/bioprinter/tune_menu.cpp` | 2 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/cocoa_press/leveling_menu.cpp` | 2 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/cocoa_press/status_screen.cpp` | 2 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/generic/bed_mesh_edit_screen.cpp` | 2 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/generic/leveling_menu.cpp` | 6 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/generic/main_menu.cpp` | 2 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/generic/move_axis_screen.cpp` | 8 | 0 | yes | ➖ |
| `src/lcd/extui/ftdi_eve_touch_ui/theme/bitmaps.h` | 2 | 0 | yes | ➖ |
| `src/lcd/extui/mks_ui/draw_extrusion.cpp` | 90 | 0 | yes | ➖ |
| `src/lcd/extui/mks_ui/draw_ui.cpp` | 15 | 0 | yes | ➖ |
| `src/lcd/extui/mks_ui/draw_ui.h` | 10 | 0 | yes | ➖ |
| `src/lcd/extui/mks_ui/wifi_module.cpp` | 20 | 0 | MOVED | ➖ |
| `src/lcd/language/language_en.h` | 23 | 0 | yes | ➖ |
| `src/lcd/menu/menu_info.cpp` | 8 | 0 | yes | ➖ |
| `src/lcd/menu/menu_motion.cpp` | 68 | 0 | yes | ➖ |
| `src/lcd/tft_io/st7796s.h` | 38 | 0 | yes | ➖ |
| `src/lcd/tft_io/tft_ids.h` | 1 | 0 | yes | ➖ |
| `src/lcd/tft_io/tft_io.cpp` | 4 | 0 | yes | ➖ |
| `src/pins/esp32/pins_FYSETC_E4.h` | 4 | 0 | yes | ➖ |
| `src/pins/linux/pins_RAMPS_LINUX.h` | 4 | 0 | MOVED | ➖ |
| `src/pins/stm32f1/pins_BTT_SKR_CR6.h` | 8 | 0 | yes | ➖ |
| `src/pins/stm32f1/pins_CREALITY_V4.h` | 54 | 0 | yes | ➖ |
| `src/pins/stm32f1/pins_MKS_ROBIN_E3_common.h` | 2 | 0 | yes | ➖ |
| `src/pins/stm32f1/pins_MKS_ROBIN_E3P.h` | 2 | 0 | yes | ➖ |
| `src/pins/stm32f1/pins_MKS_ROBIN_NANO_V2.h` | 15 | 0 | yes | ➖ |
| `src/pins/stm32f4/pins_BTT_OCTOPUS_V1_common.h` | 2 | 0 | yes | ➖ |
| `src/pins/stm32f4/pins_LERDGE_K.h` | 74 | 0 | yes | ➖ |
| `src/pins/stm32f4/pins_LERDGE_S.h` | 79 | 0 | yes | ➖ |
| `src/pins/stm32f4/pins_LERDGE_X.h` | 78 | 0 | yes | ➖ |
| `src/pins/stm32f4/pins_MKS_ROBIN_NANO_V3.h` | 15 | 0 | yes | ➖ |

## 5. Work order and notes for what is left

Done (2026-12-12): settings, board and pins, host link, pause/stop,
thermistor tables, nozzle board link (old board), board revision and the
temperature safety layer. Conformance passes on the host build.

State commands (2026-12-12, `re/notes.md` "State commands"): V3.1.25 runs
its long commands as numbered state commands stepped from the main loop.
The port keeps Marlin's blocking commands, which print the same lines, and
reproduces what shows on the link: the numbers (`HostLink::state_cmd_id`)
in M2025's warning and in `is_state_cmd:`, priority M420 waiting for a
running command and acknowledging itself, and the leveling-state line.
Fixed on the way, all on the stop path, which no test had run on the host
build: M2024/M2025 recursed through `idle()` until the stack overflowed
(on the printer: a HardFault); a second stop did not halt motion at once;
`a-STOPDDD!` had no line end. Conformance now runs M2024 and M2025.

Also 2026-12-12: a resume now keeps the link closed until the commands kept
at the pause are queued again, as stock does (`AnkerPause::deaf`); before,
commands sent right after M2023 ran ahead of the print's kept ones. The
stock G4 "hang" was a test artifact (live timing, `re/notes.md` "Open").

Next, in this order (safety first):

0. **Who heats the hotend (settled 2026-12-12, `re/notes.md` "Nozzle
   board").** Two nozzle boards exist. This printer's (STM8S, firmware
   2.0.3) is the *old* type: text protocol, and the main board heats the
   hotend on PE5 and reads its thermistor, as upstream Marlin does. The
   *new* (STM32, GCP) board heats the hotend itself. The earlier reading
   above ("most likely the new type") was wrong.
1. **Board revision + temperature watch: done 2026-12-12** (`re/notes.md`,
   "Temperature safety layer"). Read from the V3.1.25 binary and checked
   against the printer's own log (`firmware/reference/captures/marlin/
   temp_watch_lines.txt`). This printer: `hw_ver = 0`, main board V0.5.
   - `feature/anker/temp_watch_core.*`: every stock check (runaway with the
     prestable state, shock, segmented heating, two heating watches, slide
     windows, max/min counters over 20 readings, heater-on-while-off with
     the latched "Demage" fault) and the stock error report; host tests
     replay 150 logged lines and the logged heat-up byte for byte.
   - `feature/anker/temp_watch.*`: `hw_ver = N` after `start` (PD10 latch
     pulse, PC6 strap), PB12 levels by revision, nozzle board off and kill
     on errors, the fault flag in the settings (M502 clears it); heating is
     refused at the PWM level too while a fault is latched (stricter than
     stock).
   - Marlin's own MAXTEMP/MINTEMP (raw and °C), thermal runaway and heating
     watches are off for the hotend and bed: the stock checks replace them,
     with the same thresholds. OVERSAMPLENR is 8 (a reading every 80 ms, as
     stock) because the stock checks count readings.
   - Not ported, deliberately: the ADC filter (it can freeze a failing
     sensor's reading; `replacement-firmware.md`).
   - Left: `board_configure` ("Board chek" ADC straps, report only, item 6);
     the hotend type M-code that raises maxtemp to 315 (`0x0804b4be`, item 6);
     the bed MOSFET check (PE15), which stock runs only with the new nozzle
     board (item 2). HEATER_EN on faults: stock never cuts it (item 3).
2. **Nozzle board link: old type done 2026-12-12.**
   `feature/anker/nozzle_link.*` (protocol, no Marlin dependencies, host
   tests in `tests/nozzle_link_test.cpp`) and `nozzle_board.*` (UART4,
   power, type detection, M3001-M3005, threshold in EEPROM). UART4 is not a
   Marlin serial port (`SERIAL_PORT_3` off), so nothing from the board is
   read as G-code. PE5 is held off (`WRITE_HEATER_0P` gate) until the board
   type is known, and stays off with a new board.
   Still to do: the new (GCP) board (`feature/interactive/*`, with the
   V3.1.25 changes in `re/notes.md`); `serial_disable_state` from G28/G29
   (items 4-5); M3011, M3035; `M3510` (V3.1.25 `0x08048ca0`, callers not
   read yet). Power-off on temperature errors: done (item 1). When stock
   settles on the old board it prints `echo:Probe Offset Z%3.2f` and
   `nozzle->stm8s, start_ms = %d, now = %d` and may reset the probe offset
   (`re/notes.md`): to port with the probe offset (item 5).
3. **MOTOR_EN / HEATER_EN power switches: done 2026-12-13** (`re/notes.md`
   "Power switches"). Start-up drives PA7 low and PC2 high (`MarlinCore.cpp`,
   before `hw_ver`); `Stepper::enable_all_steppers` (M17 without axes) raises
   PA7 and waits 100 ms before the drivers; `disable_all_steppers` (M18/M84
   without axes, kills that stop the steppers) drops it 100 ms after the
   drivers, with a busy wait because `minkill()` runs with interrupts off.
   Stock never switches PC2 off, so neither does the port. Checked in the
   built binary: set and reset of PA7 through GPIOA BSRR in that order. Open:
   what PA7 does on the V0.5 board (homing works without it); measure before
   relying on it.
4. **Homing** (G28.cpp, motion.cpp, endstops.cpp, anker_homing/z_sensorless/
   align): print the stock transcript, decoded step by step in
   `re/notes.md` "G28" (the simulator replays it from
   `firmware/tests/fakes/stock/g28.txt`); M2024 must abort homing without
   further motion. Stock does not: it finishes homing and reads no serial
   meanwhile (captured 2026-12-11), so aborting is a deliberate fix
   (`replacement-firmware.md`).
   Status (2026-12-13): the sequence is `feature/anker/homing_core`
   (host-tested line for line against the capture, endings included); the
   Marlin binding `feature/anker/anker_homing` covers currents, StealthChop,
   TCOOLTHRS/SGTHRS, X/Y stall homing, dual-Z stall homing (which motor
   stalled first comes from a hook in `endstops.cpp`) and the G12 wipe, and
   builds with `ANKER_HOMING` on. Still to do before `ANKER_HOMING` goes on:
   (a) done 2026-12-13: probe arm and touch decoded (`re/notes.md`, "Probe
   arm and touch") and bound for the old nozzle board (this printer); the
   new board's acknowledgement arm is decoded, not bound; (b) done
   2026-12-18: the stored Z1/Z2 alignment (`feature/anker/anker_align`,
   `ANKER_ANLIGN`, which `ANKER_HOMING` now requires), decoded in
   `re/notes.md` "G36"; (c) `USE_PROBE_FOR_Z_HOMING` off together with it (a
   `#error` enforces this); (d) the stored values on this printer: stock has
   no G-code that sets them (only a successful G36 auto-align does) and the
   port's settings layout is its own, so after a flash the port starts at
   z1 0.00 instead of stock's 0.17 until G36's auto-align runs on the port,
   which needs the probe-at-point (item 5). No homing on hardware before the
   at-printer checklist.
5. **Probe and leveling** (probe.cpp, G29.cpp, anker_probe, anker_z_offset).
   Stock's probe-at-point `0x0805d364` (G29, G30, G36, M48) is partly read
   (`re/notes.md`, "G36", "Probe at point"); its inner 11-state probe is not.
   G36's auto-align is ported with it.
6. **Remaining M-codes** (M3001-M3009, M3030-M3040, M4200-M4900, M2000-M2007,
   M2030, M116, M1800-M1801) and the 3 s report with its `echo: DEBUG:` line
   (fields decoded in `re/notes.md` "State commands"; the first three are
   `HostLink::running_id()` and the step numbers). M3035 is the hotend-type
   M-code: the printer's log shows `echo: M3035 [H<hotend type>] = 0,
   hotend[260, 22.89, 1.85, 70.73]`.
7. **Planner/stepper changes** (planner.cpp/stepper.cpp, ANKER_E_SMOOTH,
   ANKER_LIN_PARAMETER, ACCELERATION_CONTROL).
8. **STM32 build**: `pio run -e ANKER_M5` in `work/m5` (inside the `m5dev`
   container) builds since 2026-12-12: 181 KB flash, 77 KB RAM (with the
   temperature layer), stock is 388 KB. Checked against stock `boost_firmware.bin`: the app is linked at
   0x08040000 with VTOR there (stock files are boot2 at 0x0800C000 + app at
   0x08040000; `scripts/package.sh` builds that layout), UART pins as stock
   (PA9/PA10, PD8/PD9, PC10/PC11), and the same clock
   (8 MHz crystal, PLL M=8 N=336 P=2 Q=7, 168 MHz). Rebuild it after every
   step; not flashable until items 0-5 are done. Before the first flash,
   settle whether any update path writes boot2's flash area (the stock file
   carries boot2's bytes): mlboot is never flashed (`docs/ota/brick-vectors.md`).
9. **Porting kit for future Marlin versions** (later, after the port works;
   added 2026-12-13). The patch is tied to 2.1.3's lines; someone porting to
   a Marlin years from now, without git history, needs the changes by
   meaning. Today about 88% of the code (2,624 lines) is in self-contained
   files (`feature/anker/*`, the pins file) and 365 lines touch 22 upstream
   files, mostly one- to three-line hooks; the settings list and the tests
   (simulator, conformance, captures, `re/check_homing.py`) already work
   across versions. To add:
   - a marker on every edit in an upstream file, e.g.
     `// M5-HOOK(temp-watch-sample): run the stock checks after each new reading`;
   - `HOOKS.md`, generated: per hook, the anchor in words (function and the
     statement it follows), intent, code, stock evidence and covering test,
     with a checker that fails the build when the code and the list disagree;
   - `PORTING.md`: get the new Marlin, copy `feature/anker/` and the pins
     file, apply the settings (fixing the renames it reports), re-apply each
     hook by its anchor, build, run the host tests and conformance, then the
     hardware checklist; plus the few Marlin APIs our files rely on.
10. **Settings audit against the binary** (before the first flash; added
   2026-12-13). Nine homing settings taken from the GPL source contradicted
   the decoded V3.1.25 (feed, back-off, stall currents, Z thresholds, Z after
   homing) and were corrected; `re/check_homing.py` now checks them. Every
   other `[GPL]`-tagged value in `config/m5-settings.txt` gets the same
   check against the binary (the decoded firmware is the source of truth),
   with a gap-gauge or caliper test written for any value the binary cannot
   settle.
