# At the printer: everything that needs you there

One list of every check that needs someone at the printer (motion, a power
cycle, handling filament, measuring). Nothing here runs while you are away.
Tick items off with the date and move results into the linked file.

**Nothing here opens the printer or needs a multimeter.** Measurements are
gap gauges slid under the parked nozzle and calipers between a moving and a
fixed part of the machine with the head parked (diagram:
https://claude.ai/artifact/XCLSd3zb6Pk26VoDyHqiee). **Nothing is placed on the bed while the printer moves**:
stock's G28 lowers the nozzle onto the plate at the back-left corner and at
the centre (`marlin/tests/hardware/homing-measurements.md`).

**Never send `G36` to stock** without a letter (that is the auto-align:
G28 plus probing), and never `G36 S` or `G36 T`: on stock they never
finish and can turn into the auto-align (`firmware/docs/marlin/stock-bugs.md`
#8). Stock's stored alignment is read with `M503` (`; anker anlign:`).

Before any of it: printer on direct USB (no hub; the cable and port at the
printer were moved on 2026-12-14, so if adb is missing, drops, or gives
cut-off lines or missing replies, reseat or move that cable before
suspecting firmware), bed clear, hotend cold
unless a step says otherwise. Stop anything unexpected with `M2025,M2024`
(the driver's Stop) or the power switch.

## Next visit (stock firmware, nothing flashed)

- [ ] **Homing baseline on stock** (#1-#7). Gap gauges (0.05-2.00 mm) and
  calipers, bed clear. Three G28 runs from different starting
  points; nozzle height, repeatability, gantry level left/right, X and Y home
  positions by calipers with the head parked at Z10, no probe mark.
  Procedure and table: `marlin/tests/hardware/homing-measurements.md`. This
  is the baseline the port must later match.
- [ ] **What PA7 (`MOTOR_EN`) does on this board** (#8, same file). Stock
  drives PA7 high on a bare `M17`: after one, move away and back, and the
  2.00 mm gauge reading at X117 Y117 must not change; after `M18` the gantry
  moves freely by hand, and a new G28 gives the same reading. A change
  means PA7 high cuts or upsets the drivers on V0.5 (`marlin/re/notes.md`,
  "Power switches"); tell me before the port is flashed.
- [ ] **Driver smoke test (N3)**: the cross-compiled driver test binary over
  adb with Anker's app paused, starting with query-only steps, then a homing
  you watch (`firmware/TO-DO.md`, top).
- [ ] **Bare `M3003` after a cold boot**: power-cycle (wait for the fans to
  stop before powering back on), then confirm the nozzle probe works without
  Anker's `M3003 V<n>` write. Never send `M3003 V`.
- [ ] **Filament runout**: how `material_detect.ko` reports it; needs a
  filament pulled out and reinserted.
- [ ] **Power-loss warning time**: how long `poweroff_detect` (GPIO `PA01`)
  gives before power is gone; needs a power cut, logged over adb.

Can be done remotely instead (no motion, no power cycle), listed so they are
not forgotten: `/dev/net/tun` exists; `cmd_efuse read CHIP_ID` is unique and
non-empty (check only, never print it); the `M420` and nozzle-board
conformance scenarios against the live link.

## Before the first flash of the port

- [ ] Settle, at the desk, whether any update path writes boot2's flash area
  (mlboot is never flashed; `docs/ota/brick-vectors.md`).
- [ ] **Prove the backout path**: flash stock V3.1.25 onto the printer
  already running V3.1.25, through Anker's route; version line, replay and
  settings comparison must all pass (`firmware/docs/marlin/replacement-firmware.md`,
  "Backout plan").
- [ ] Right before the flash: `M503`, `M3003`, `M3034`, `M3035` backed up.
  Write down the `; anker anlign:` `z1`/`z2` values (this printer: 0.17,
  0.00): no G-code can put them back, and the port starts at 0.00 until
  its G36 auto-align is ported and run (`marlin/inventory.md` §5 item 4d).
- [ ] Right before the flash, same visit: redo the stock #4/#5 caliper
  readings from the same edges, so stock and port are compared like for like.
- [ ] Inventory §5 items 0-5 done and the port's printer build passing.

## After the port is flashed

- [ ] Within 10 s the version line; replay checks (query-only); settings
  restored and compared line by line; `M3003` reads as before. Any mismatch:
  back out.
- [ ] **G36 on the port** (single-motor moves, you there): `G36 T` prints
  ` Z1_value:0.00 Z2_value:0.00` and `ok`; `M114`, then `G36 A0.1`,
  `G36 A-0.1`, `M114`: Z1 alone moves up 0.1 mm and back, both reports show
  the same Z (the port keeps the logical Z, as stock's G28 does after
  `z1_align`); `M503` shows `; anker anlign:` with `z1:` and `z2:`.
- [ ] **PA7 on the port** (#8) before its first homing: bare `M17`, a
  small move (`G91`, `G1 X10 F600`, `G1 X-10 F600`, `G90`), it must move and
  come back smoothly; then `M18`, gantry free by hand.
- [ ] **Probe arm pulse** (#9) during the first homings: transcript clean
  (touches agree, no timeout, no first touch near 0) and #1 in tolerance
  with the 10 ms PC10 pulse; otherwise rebuild with 500 ms and repeat.
- [ ] **First homing of the port, watched**, then the same gauge
  measurements as the stock baseline (#1-#8); the port passes only within
  the tolerances in `marlin/tests/hardware/homing-measurements.md`.
- [ ] The port's link log has no `pin name is invalid` lines (stock's
  null-pointer bug, fixed in the port).
- [ ] **Read boot1's vector table** (address `0x00000000`, first 32 bytes,
  read-only, no motion) from the port, and run `marlin/re/emu_tmc_read.py`
  with the words at `0x08` and `0x10`: settles whether stock's bug drove PA7
  or PA15 low on every TMC read (`marlin/re/notes.md`, "`pin name is
  invalid`"). Needs a read-only memory-read command in the port; not built
  yet.
- [ ] The G28 transcript from the port passes `marlin/re/check_homing.py`.
- [ ] Heat-up checks (temperature safety layer) with you there.

## Done

(nothing yet)
