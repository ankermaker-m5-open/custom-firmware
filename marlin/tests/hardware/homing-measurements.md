# Homing: physical measurements, stock against the port

The decode (`../../re/notes.md`, "G28") and `../../re/check_homing.py` settle
every homing value from the stock V3.1.25 binary. What no capture can show is
where the nozzle physically ends up, so this procedure measures it, first on
stock (the baseline), then on the port. The port passes when its numbers match
stock's within the tolerances below.

**Nothing here opens the printer, no multimeter is needed, and nothing is
placed on the bed while it moves.** Heights are read with gap gauges slid
under the parked nozzle by hand; X and Y with calipers between a moving and a
fixed part of the machine, with the head parked.

Run it only with someone at the printer, bed clear, hotend cold (below 165 °C,
so stock does not wipe), heaters off. Every step is a G28, a small move or a
read; stop with `M2025,M2024` (or the power switch) on anything unexpected.

## Tools

- Feeler (gap) gauges: 0.05, 0.10, 0.20 mm, and a 2.00 mm gauge or a stack.
- Calipers (0.01 mm) with a depth rod.

**Nothing goes on the bed while the printer homes.** Stock's G28 lowers the
nozzle onto the plate at the back-left corner (X1 Y248) until the Z motors
stall, touches the centre (X117 Y117) at least twice, and, if the touches
disagree, makes short random moves around the centre close to the plate. The
gauges are only slid under the nozzle by hand while it is parked, and taken
out before the next move.

### What #4 and #5 are for

Homing sets X=0 and Y=0 where the motors stall against the frame. If the
port's stall settings landed a few tenths of a millimetre away from stock's,
the printer would report the same coordinates and every print would still be
shifted. So the head is parked at the same coordinates after each homing and
the distance between a moving part and a fixed part is measured by hand, at
the same height, away from the plate: for X the X carriage to the gantry's
left end; for Y (the bed carries Y) an edge of the bed plate (the aluminium,
not the magnetic sheet) to a fixed part of the frame it faces. Use the
calipers' end on one face and the depth rod out to the other. Note which two
faces you used and use the same two every time; read twice and keep the
mean; hands off the gantry while measuring (a push can move an enabled axis
by a step). Diagram: https://claude.ai/artifact/XCLSd3zb6Pk26VoDyHqiee

## Measurements

Repeat #1-#5 three times on stock, then three times on the port, homing from a
different starting point each time (after `G28`, move away with
`G1 X200 Y30 F3000`, `G1 X30 Y200 F3000`, `G1 X100 Y100 Z20 F3000`).

| # | What | How | Stock baseline (fill in) | Port passes if |
|---|---|---|---|---|
| 1 | Nozzle height after G28 (reported Z 2.00) | Slide gauges under the nozzle at X117 Y117: the 2.00 mm gauge (or stack) should just drag; note the largest gauge that slides | | within 0.05 mm of stock's mean |
| 2 | Repeatability of 1 | Spread of the three readings | | spread no larger than stock's + 0.05 mm |
| 3 | Gantry level (Z1/Z2 alignment) | After G28, `G1 Z2 F600`; with the gauge method, read the nozzle gap at X10 Y117 and X225 Y117. Note stock's `M503` `; anker anlign:` values with it: G28 raises Z1 by `z1` (0.17 here) after homing Z | | left-right difference within 0.05 mm of stock's, with the same stored `z1`/`z2` (until the port's G36 auto-align exists, the port starts at 0.00: compare only after it has run) |
| 4 | X home position | After G28: `G1 Z10 F600`, `G1 X5 Y117 F3000`. Calipers: X carriage's left side to the gantry's left end | | within 0.2 mm of stock's mean |
| 5 | Y home position | After G28: `G1 Z10 F600`, `G1 X117 Y240 F3000` (another Y if the gap is too big; write it down). Calipers: bed plate edge to the frame part it faces | | within 0.2 mm of stock's mean |
| 6 | Probe touch force | After the G28s, look at the sheet at the centre and at the back-left corner (nothing placed on it): no new dent or drag mark | | same as stock (no mark) |
| 7 | Transcript | The link log of each G28 | | `check_homing.py` passes on it (add it to `TRANSCRIPTS`) |
| 8 | Motors still step with PA7 high (`MOTOR_EN`) | Stock drives PA7 high on a bare `M17` and low on `M18`/`M84` (`../../re/notes.md`, "Power switches"); what that does on this board is unknown. After G28 and #1: `M17`, then `G1 Z10 F600`, `G1 X30 Y30 F3000`, `G1 X117 Y117 F3000`, `G1 Z2 F600`, and repeat #1's gauge reading. Then `M18`: the gantry should move freely by hand; `G28` again and repeat #1 | | the same gauge reading as #1 before and after both; no grinding or skipped-step noise |
| 9 | Probe arm pulse (PC10, port only) | The port arms the old nozzle board with a PC10 low pulse of `ANKER_PROBE_ARM_LOW_MS` (10 ms) before each descent; stock's is one main-loop pass, length unknown (`../../re/notes.md`, "Probe arm and touch"). Three G28 with the default; read #1 and the transcript | | every probe pass: touches agree (`diff` under 0.05), no ` probe timeout!!`, no `Z homing first` near 0, no `HOME_Mult_det`, #1 within its tolerance. If not: rebuild with 500 (the GPL's value) and repeat |

#9 needs nothing but the transcript and the #1 gauge reading. A failed arm
shows up as a timeout (the probe never fires), a first touch near 0 (it
fired before the nozzle moved) or touches that never agree.

#4 and #5 compare hand readings taken weeks apart, so note exactly which edge
and point you measure from; if in doubt, redo the stock readings right
before flashing the port, in the same visit as the port's.

#8 answers the open PA7 question without opening the printer: if PA7 high
cut the drivers, the moves after `M17` would not happen (or would lose steps)
and the gauge reading would change. Run #8 on stock before the port's first
homing, and again on the port.

Record each reading with the firmware version and date in this file under
"Results". A port reading outside its tolerance blocks the port's homing until
explained.

## Results

(none yet)
