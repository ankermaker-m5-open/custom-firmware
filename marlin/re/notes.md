# Stock firmware V3.1.25: what the binary does

Read from `boost_firmware.bin` V3.1.25 (the version on the printer), loaded at
`0x0800C000`, with `arm-none-eabi-objdump -D -b binary -m arm -M force-thumb
--adjust-vma=0x0800C000`. Strings are reached with `movw`/`movt` pairs, so to
find the code that prints a string, take the address where the string starts
(after the previous NUL) and grep for `movw ... #<low 16 bits>`.
`xref.py` does the literal-pool variant, which this build does not use.

Anker's GPL source is V3.0.75. Where the two differ, this file is the
reference for the port, and the simulator follows it.

The file holds two programs. Offsets below are file offset + `0x0800C000`.

## Image layout and boot

| Flash | File offset | What |
|---|---|---|
| `0x08000000` | not in the file | boot1, 48 KB (`M3009` CRC-checks it) |
| `0x0800C000` | `0x00000` | boot2, `ANKER_V8111_BOOT_V1.0.3` (string at `0x0800D000`). Keil build, -O0. Initial SP `0x200051b0`, RAM below that only. Holds the IAP receiver ("iap connect ok!", "iap start, bytes = %d, crc = 0x%x") and the routes that pass nozzle / material updates through ("route:ingenic->nozzle, ..."). Zero-padded to `0x34000`. |
| `0x08040000` | `0x34000` | the Marlin app. V3.1.25 is a Keil build (SP `0x20019b78`, reset `0x08040359`); V3.2.2 is a GCC build (SP `0x2001ffd8`, like the 2.1.3 port). |

- boot2 jumps to the app by loading SP and the reset vector from
  `0x08040000` / `0x08040004` (`0x080119f8`). Its flash writer starts at
  offset `0x40000`, appends the CRC at `BOOT_END` and checks it over
  `0x08040000`; the app region ends at `0x08100000` (768 KB).
- The boot2 regions of stock `boost_firmware.bin` v3.1.25 and
  `marlin_firmware.bin` v3.2.2 are byte-identical (sha256 starts
  `ff037a6392d3bd96`). `scripts/package.sh` puts that region in front of
  the port's app, so the port's file has the stock layout.
- `upgrade_app` (Linux side) seeks to offset 0 and sends the whole file,
  with a CRC-32 over all of it. Which bootloader stage takes a `marlin`
  file (boot1 writing from `0x0800C000`, or boot2 after stripping) is not
  settled; the stock layout works either way, and the first flash test
  (stock v3.1.25 onto itself) goes through the same path.
- boot2 starts the independent watchdog (`0x08012b6c`): unlock, prescaler
  /64, reload left at `0xFFF` (about 8.2 s), frozen while a debugger halts
  the core. Nothing can stop it once started, so the app must keep it fed.
  The 2.1.3 port does (`USE_WATCHDOG`: `IWatchdog.begin(4 s)` in `setup()`,
  well inside 8 s).
- Clock: the app's `SetSysClock_PLL_HSE` (`0x08047986`) uses an 8 MHz
  crystal, PLL M=8 N=336 P=2 Q=7 (168 MHz), as the port's build does.
- UART pins the app sets: USART1 PA9/PA10 (AF7, debug), USART3 PD8/PD9
  (AF7, Linux link), UART4 PC10/PC11 (AF8, nozzle board). The STM32
  framework's defaults differ (USART3 on PB10/PB11, where PB10 is the Z2
  StallGuard input), so the port's board environment names these pins.

## RAM layout (as far as read)

| Address | What |
|---|---|
| `0x2000000a` | main queue `ring_buffer.length` (u16) |
| `0x2000000c..` | main queue `index_r`, `index_w`, then 98-byte entries (`MAX_CMD_SIZE` 96 + `skip_ok` + port) |
| `0x20004ca0` | priority-command buffer (Anker `ANKER_M_CMDBUF`): length u16, read index u16 at +2, write index u16 at +4, 10 entries of 98 bytes from +6 |
| `0x2000c4e4` | last accepted frame, first 24 bytes (repeat check) |
| `0x2000c4fe` | CRC of the last accepted frame (u16; `0xFFFF` = none) |
| `0x2000c500` | frame receiver state (0 idle, 1 in payload, 2 in checksum) |
| `0x2000c504` | frame start time (ms) |
| `0x2000c508` | bytes received (u16); `0x2000c50a` position of `*` (u16) |
| `0x2000c50c` | frame buffer, 1024 bytes |
| `0x200152d8` / `0x200152db` | planner `block_buffer_head` / `block_buffer_tail` (u8) |
| `0x2000c914` | state-command record: depth of the command stack (u8 at +4), stack of 16-byte entries from +8, running command number (u16 at +0xa8, 23 = none), step (+0xac), previous step (+0xb0), port (+0xb4), skip_ok (+0xb5); see "State commands" |
| `0x2000c910` | set while a state command at the head of the priority buffer waits |
| `0x20018e0c` | `marlin_state`: 0 before `setup()` ends, 1 after a fatal error, 3 running, 4 from G28 (or G36) start, 5 from G29 start, back to 3 when the command stack empties; 4 and 5 change `+ringbuf` (see below) |
| `0x20018f0c` | 1: print the 3 s ` T:` / `echo: DEBUG:` report |

## `+ringbuf` (function at `0x080497b8`)

```
moves  = (block_buffer_head - block_buffer_tail) & 127   // BLOCK_BUFFER_SIZE 128
idle   = (moves < 4) && (queue length == 0)
if state(0x20018e0c) is 4 or 5:  queued = length,           capacity = 200
else if moves < 33:             queued = length + moves,    capacity = 328
else:                           queued = length + moves - 5, capacity = 328
print "+ringbuf:%d,%d,%d\n" queued, capacity, idle
```

So `queued` counts planned moves as well as queued commands. Two slow G1
moves read `+ringbuf:2` until they finish, as seen live. The capacity of 328
is a constant; the real limits are below.

## Frame receiver (inlined in `get_serial_commands`, around `0x0806254a`)

- Serial is only read while the main queue holds at most 199 commands, for at
  most 100 ms per call, and not while a state at `0x20005614+12` equals 6.
- Per byte: if a frame is open and more than 200 ms have passed since its
  `@`, print `Multi pack recv timeout\r\nRequest retry\r\n` and drop it, then
  handle the byte as if idle (so the timeout is reported when the next byte
  arrives, as seen live).
- `@` opens a frame. Every byte is stored; at 1023 bytes:
  `Request retry\r\nMulti pack too long.\r\n` and the frame is dropped.
- `*` moves to the checksum state; the frame is processed when the 5th byte
  after `*` arrives (4 hex digits plus the line end).

## Frame processing

1. CRC-16/XMODEM (nibble table at `0x08068188`) over the bytes between `@`
   and `*`, compared with `strtoul(hex, 16)`. Mismatch:
   `Request retry\r\nCrc check failed,%04X != %04X,%s\r\n`.
2. `cmd_cnt` = commas + 1. **If `200 - queue length <= cmd_cnt`**: print
   `+ringbuf`, then `ok` and forget the last CRC if the frame starts with
   `M2021`, else `waiting\r\nInsufficient queue space!\r\n`. So a 200-command
   frame is refused even when the queue is empty (seen live), and 199 fits.
3. Repeat check: if the `*` is at index 17 or more and the CRC equals the last
   accepted one: print `ok\r\ncrc collision...\r\n`; if the first 24 bytes also
   match the last frame, print `Repeat packet\r\n` and drop the frame.
4. Remember the first 24 bytes and the CRC; split on `,` and for each command:
   - `blockcmd` is set by the first blocking command (table below); that
     command and every command after it in the frame are queued with
     `skip_ok` false, so they print their own acknowledgement when they run.
     Commands before it have `skip_ok` true.
   - `^...` is turned into `M...` and treated as a priority command.
   - Priority commands go to the 10-entry priority buffer instead of the
     queue: `M115 M116 M155 M290 M420 M2021 M2022 M2023 M2024 M2025 M3003
     M3034` (and any `^` command).
   - `M114` prints the position at once (`0x08046b62`), then is queued.
   - Everything else is queued.
5. If no command in the frame blocks: print `ok\r\n` and `+ringbuf`.
6. If the number queued differs from `cmd_cnt`: forget the last CRC and print
   `pack dissymmetry,statics:%d cmd_cnt:%d` (format at `0x08068875`).

### Blocking commands (`is_block_cmd`, `0x08057278`)

Inverted from V3.0.75 (which listed the non-blocking ones). V3.1.25 lists the
blocking ones:

- G: `G4 G28 G29 G30 G36` (table at `0x080662c4`)
- M: `M48 M109 M190 M303 M400 M420` (table at `0x080662d8`)

Note `M420` is both a priority command and a blocking one, and `G34` is not
blocking.

## State commands (V3.1.25's command executor), read 2026-12-12

V3.1.25 does not run long commands to completion inside the G-code
dispatcher, as Marlin does. It runs them as **state commands**: the
dispatcher only starts one, and the main loop calls its handler once per
pass, with a step number, until the handler finishes it. Anker's V3.0.75
source has none of this.

**The table** (`0x08066144`, 24 entries of 16 bytes: number, letter, code,
handler as a member function pointer). The number is what shows in
messages:

| # | Command | Handler | # | Command | Handler |
|---|---|---|---|---|---|
| 0 | G0, G1 | `0x0805bf80` | 12 | M109 | `0x0805af98` |
| 1 | G2, G3 | `0x0805c430` | 13 | M190 | `0x0805afe2` |
| 2 | G4 | `0x080574e4` | 14 | M303 | `0x0805b02c` |
| 3 | G12 | `0x080575f8` | 15 | M400 | `0x0805b894` |
| 4 | G28 | `0x08057750` | 16 | M402 | `0x0805b8d4` |
| 5 | G29 | `0x08058320` | 17 | M410 (stop) | `0x0805b97c` |
| 6 | G30 | `0x0805948c` | 18 | M420 | `0x0805ba00` |
| 7 | G36 | `0x08059758` | 19 | M501 | `0x0805bea0` |
| 8 | G92 | `0x0805a230` | 20 | M502 | `0x0805bea0` |
| 9 | M18, M84 | `0x0805cf08` | 21 | M504 | `0x0805bea0` |
| 10 | M48 | `0x0805a3a8` | 22 | M4899 | `0x0805cd34` |
| 11 | M92 | `0x0805adac` | 23 | none (default) | `0x08057380` |

The dispatcher (`0x080498a0`) maps G1 and G3 and M84 to their neighbours'
entries (G28 at `0x08049a10`, G29 at `0x08049e84`, G36 at `0x08049ea0`).

**Starting one** (`0x0805d0dc(number)`): if a command is running (number
not 23), print `Warning: Current command %d is being overridden by command
%d.` and finish the old one (below). Then record the new number with step 0,
and its port and skip_ok from the queue entry being run. G28 also sets
`marlin_state` 4, G36 4, G29 5.

**Finishing** (`0x0805d038`): number 23, step 0; if the command stack is
empty, `marlin_state` = 3; unless skip_ok, print `+ringbuf:...` and then
`ok\n` (`0x0806a037`, no `\r`) on the command's port. This is the
`+ringbuf:<n>,328,1` then `ok` seen at the end of G28 and M400, and why a
blocking command's `+ringbuf` comes before its `ok`.

**Calling** (`0x0805d284(number, resume step)`): pushes the running command
(to resume at the given step) and the new one onto the stack (9 entries;
beyond that `echo:The command depth exceeds the maximum length.
cmd_id=%d.`), and leaves the running number at 23; the main loop then pops
the new one, and pops the caller when it finishes. Callers: G28 step 10 calls
G12 (resume at 12) after parsing `G12 M`, when `0x0804f710(1)` returns 1;
G36 calls G28; G12 calls whatever its script needs.

**G12** runs built-in scripts, one command per call, each started through
the table (pairs of number and text): `0x08066700` (11 commands: `G92 E0`,
`G1 X130 Y237 F3000`, `G1 X225 Y237 E10 F3000`, `G1 Z10 E0 F1200`,
`G1 E-5 F3600`, `G4 S10`, `G1 Z0.2 F600`, `G1 Y236 F1000`,
`G1 X140 Y236 F1000`, `G92 E0`, `G1 Z2 F600`) and `0x080667e8` (3: `G92 E0`,
`G1 X10 F3000`, `G1 X200 F3000`). This is where Anker's own `G4 S10` runs.

**The main loop** (`0x08062284`), each pass:

1. If nothing runs (23) and the stack is not empty, pop the top entry.
2. If a command runs, call its handler.
3. Priority buffer, while `marlin_state` is not 0 or 1: take the oldest
   entry and parse it. `0x080572e4` checks whether its letter and code
   (as written: G1, G3 and M84 are not in the table) are in the table; when
   they are, it prints `is_state_cmd:%c%d %d %d\r\n` (letter, code,
   `marlin_state`, number of the running command or 23).
   - Not in the table (M2021-M2025, M3003, M290...): runs at once, between
     two steps of whatever is running, even during G28 and G29.
   - In the table (M420, or a `^` command such as `^400`): runs only when
     nothing is running; otherwise it waits at the head (`0x2000c910` set)
     and **everything behind it in the priority buffer waits too**. It is
     checked (and reported) once when it first waits and again when it
     runs. It then runs as a state command and finishes with `+ringbuf` and
     `ok` unless its frame gave it skip_ok (priority entries keep skip_ok,
     written at `0x08062a56`). M420 is a blocking command, so it always
     acknowledges itself.
   After a priority command the running command's line is parsed again.
4. Read serial (frame receiver, above), then the usual idle work.

Seen in the printer's log (`maker_app.log`, 66 times): a frame holding only
`M420 S1` gets no `ok` when it arrives; then

```
is_state_cmd:M420 3 23
echo:current bed leveling state: enabled-1, valid-1, new state-1
echo:Bed Leveling ON
echo:Fade Height 1.00
+ringbuf:0,328,1
ok
```

**Stop.** M2024 (`0x0804780c`) only flags a stop request and sets the pause
module's state (`0x20005614+12`) to 6, which stops the frame receiver
reading serial. The stop itself (`0x08047150`: clear the queue,
`0x0805dd5c`: quick stop and `a-STOPDDD!`, heaters off) runs from the pause
step function, which only the idle handler (number 23) calls: **a running
long command finishes first.** Seen live 2026-12-12: M2024 during `G4 S3`
was acknowledged at once, the dwell ran its full 3 s, then `+ringbuf`,
`ok`, `a-STOPDDD!`. In the 2026-12-11 captures M2024 during G28 let homing
carry on, and later frames got no answer until it ended. By the same path
an M2024 during an M109/M190 heat-up stops only when the target is reached. M2025 (`0x080470f2`, a callback the pause module installs
at `0x08061f98`) clears the queue and starts number 17, whose handler calls
the same stop; starting it prints the warning when a command was running.
So the number in the warning is the running command's: 2 for a stuck G4
(seen live), 4 during G28, 12 during M109.

**The 3 s report** (`0x08062f86`, every 3000 ms while `0x20018f0c` is 1):
` T:...` (`0x0805196c(1)`), then
`echo: DEBUG:%d %d %d %d %d %d endstop:%d %d %d %d %d %d %d`:

| Field | Value |
|---|---|
| 1-3 | running command number, its step, its previous step (`23 0 0` when idle; `4 9 6` in G28; `2 2 1` during a dwell; `17 1 0` during M2025's stop) |
| 4 | always 0 |
| 5-6 | the stepper timer's ARR and CNT (timer object 2 at `0x200052f8`; 1999 when idle, about 61 while homing) |
| 7 | bit 0 `endstops.enabled` (`0x20010a58`), bit 1 `endstops.z_probe_enabled` (`0x20010a6b`), bit 2 `endstops.enabled_globally` (`0x20010a59`), bits 3-4 the debounced Z1 and Z2 DIAG states (`0x20010a63/64`). 5 while G28 homes X, Y and Z, 7 while it probes, 0 after |
| 8 | `endstops.live_state` (`0x20010a5a`, u16) |
| 9 | `0x200156f8 \| (0x200156f9 & 0x7f) << 1`: two flags next to the axis-stop flag `0x200156f7` that `%c-STOPDDD!` sets; 0 in every capture |
| 10 | `0x20018e9c`: endstop poll count (u16, wraps; `0x08045ff8` reads X PC14 (GPIOC IDR bit 14, `0x08046004`), Y PE10, Z1 PD14, Z2 PB10, probe PB0 each call) |
| 11 | `0x20018e9e`: polls while bit 2 of field 7 is set (u16) |
| 12-13 | PD14 (Z1 DIAG) and PB10 (Z2 DIAG) pin levels now |

**Bed leveling on/off** (`set_bed_leveling_enabled`, `0x08052820`) prints
`echo:current bed leveling state: enabled-%d, valid-%d, new state-%d\r\n`
on every call: the old state, whether the mesh is valid, the requested
state. Valid means a mesh exists (grid spacing non-zero) and every point is
within 2 mm either way (Anker's `abl_is_valid` in the GPL source). It only
switches on with a valid mesh. Calls seen: boot (settings load, `enabled-0,
valid-1, new state-0`), G28 start and end, every M420 S.

## Pause and resume (`anker_pause`, around `0x08047190` and `0x08047472`)

When the planned moves have drained after `M2022`, the queue is cleared
(the waiting commands are saved) and the park sequence is queued:

1. `G1 Z<z+2> F1800`   (only while the layer number at `0x2000c390` is 10 or less)
2. `M204 S500`
3. `G1 X10 Y0 F9000`
4. `M204 P<accel> T<travel accel>` (format `M204 P%3.0f T%3.0f`)
5. `G1 Z<z> F1800`     (same condition as 1)

Live this read `+ringbuf:5,...` once serial reopened. `M2023` queues:

1. `M204 S500`
2. `G1 Z<z+2> F1800`   (layer 10 or less)
3. `G1 X<x> Y<y> F9000`
4. `G1 Z<z> F1800`
5. `G1 F<feedrate>`
6. `M204 P<accel> T<travel accel>`

then, once the queue is empty and the planner idle (step 5,
`0x080475ec`), the saved commands. From the start of the resume
(`0x08047496`) until the saved commands are back (`0x08047736`) the state
at `0x20005614+12` is 6, so **no serial is read during a resume**:
commands sent right after M2023 come after the print's saved ones. V3.0.75
parked with `G1 X10 Y0 F12000` and had no `M204` lines.

## G28 (state command 4), read 2026-12-12

The handler (`0x08057750`) has 16 steps; the `echo: DEBUG:` line shows the
step. Its transcript is the same in every capture (motion check and
`probe_z_final.txt` line for line; only measured values differ), and the
simulator replays it (`firmware/tests/fakes/stock/g28.txt`, checked against
the second capture). In order:

| Step | What | Lines (helper) |
|---|---|---|
| 0, 14 | wait for the planner | |
| 10 | calls G12 (`parse("G12 M")`, `0x0805d284(3, 12)`, resuming at 12) when `0x0804f710(1)` returns 1; never seen in a capture | |
| 2 | save TMC currents and switch X/Y to SpreadCycle; leveling off | `echo: save_hominng_current=...` (`0x080561c0`), `=====stepperX/Y.stored.stealthChop_enabled set success=====`, `echo: set_stepping_mode=1 1 1 1` (`0x08056344`), `echo:current bed leveling state: enabled-1, valid-1, new state-0` |
| 3-6 | raise Z to 10 and report (the DEBUG line shows `4 5 4` here) | `X:<start x> Y:<start y> Z:10.00 ...` |
| 7 | X: two sensorless passes, then the travel check | `echo: start-sensorless=500 0 0 0`, `echo: homing_threshold=80 80 105 105 1 1 1 1` (`0x08056a98`), `X-STOPDDD!` (`0x0805f32c`), `echo: end-sensorless=0 0 0 0`, `echo: homing_threshold=80 80 105 105` (`0x08056994`), twice; `======axis: 0======pos: -10.000000, threshold: -15.000000=======` (`0x080449c0`; beyond the threshold: `Homing Failed`); `echo: restore_stepping_mode=...`, `echo: restore_hominng_current=...` |
| 8 | Y, the same | `start-sensorless=0 520 0 0`, `Y-STOPDDD!`, `axis: 1 ... pos: 10.00..., threshold: 15.000000` |
| 9 | Z1 and Z2 by StallGuard, two passes | `start-sensorless=0 0 2000 2000`, `echo: endstop-hitZ2=8 2` / `Z1=12 0` (from the endstop poll `0x08045ff8`), `Z-STOPDDD!`, ` trigger!!` (`0x0805f91c`); `echo: at_home= ...` (`0x080468d4`), `echo: z1_align=`, `echo: z2_align=` (or `echo: run_align closed`) |
| 13 | Z by the nozzle probe, twice | `X:1.00 Y:248.00 Z:6.01 ...`, `probe_start` (`0x0804ec60`), `Z-STOPDDD!`, ` probe trigger!!`, `echo: Z homing first=<z>`, then `echo_<2-0> = Z homing try:0 Probe Z at:<z> diff:<d> <z> 2157` (`0x0804f710`); `echo: at_home= <z> -0.1600 0.1600 0.0000` |
| 15 | leveling on, move to the centre, finish | `echo:current bed leveling state: enabled-0, valid-1, new state-1`, `X:117.00 Y:117.00 Z:2.00 ... Z:760`, `+ringbuf:2,328,1`, `ok` |

### Step and helper details (decode in progress, 2026-12-13)

- **Step 1** (`0x080577d6`): `0x0804626c(7)` asks whether any axis needs
  homing; with `O` and nothing to do, it jumps to step 15 (done). The axes
  asked for go to `0x2000ca38` (bit 0 X, bit 1 Y; Z handled at
  `0x08057ce2`); none named means all.
- **Step 2** (`0x08057826`): clears the pause module's layer counters
  (`0x2000c390`, `0x2000c388`) and `0x2001570c`; `save_current(axes)`;
  `set_stepping_mode(axes)`; keeps `planner.leveling_active` in
  `0x2000ca3c`; leveling off (`0x08052820(0, 1)`), then step 3 (wait for
  motion) if that changed anything, else step 4.
- **Step 4** (`0x080578bc`): with X or Y to home, loads homing feed rates and
  accelerations (`0x200152e0`: 100, 100, 100, scaled into `0x20015328`).
- `save_current(axes)` `0x080561c0`: X to **700 mA**, Y to **900 mA** (old
  values kept in `0x2000c1a4/a8`), then prints the four drivers' actual
  currents (X, Y, Z, Z2; driver objects `0x20015ae4/b34/b84/bd4`, 0x50
  apart, current at +0x48): `673 887 795 795`.
  `restore_current(axes)` `0x0805628c` puts the saved ones back and prints
  again: running currents X 795 mA, Y 1546 mA, Z and Z2 795 mA.
- `set_stepping_mode(axes)` `0x08056344` and `restore_stepping_mode`
  `0x08056810`: X and Y normally run in SpreadCycle (`M503`: `M569 S1`
  lists Z only); for homing each is switched to **StealthChop**, which the
  TMC2209's StallGuard needs (GCONF, read back; a mismatch prints
  `Error:Homing Error X_AXIS` and `echo: homing - E_HOME_X_ERROR` for either
  axis, the same text), with the hybrid threshold (TPWMTHRS, register `0x13`)
  at 251 (the GPL's `M569 S1 X Y` + `M913 X251 Y251`), and the
  `=====stepperX/Y.stored.stealthChop_enabled set success=====` line. The
  printed numbers are each driver's StealthChop flag (1 while homing, back to
  0 for X then Y as each is done).
- Cross-checked by `re/check_homing.py` (in `tests/run.sh`): every value above
  against both complete G28 captures, the printer's `M503`, the GPL pins file
  and, where the research repo is present, the instruction in the binary.
- Live check 2026-12-13 (read-only, no motion): `M503` is identical to the
  2026-12-10 capture, so the currents, thresholds and stepping modes the
  check uses are still what the printer runs. `M122` is accepted (`ok`,
  `+ringbuf`) but prints nothing on the link in 25 s: V3.1.25 has no TMC
  report there. The command that prints `X TCOOLTHRS:%d` .. `Z2 TCOOLTHRS:%d`
  (`0x0804c2ee`) is a setter for the homing TCOOLTHRS values
  (`0x20015ad4..e0`), so it is not a way to read them.
- Marlin 3.2.2 (the newer stock in the OTA bundle, a GCC build) homes from a
  different lineage: most of these lines are gone and `echo: G2001 running`
  (GPL) is back. The printer runs V3.1.25, so the port follows V3.1.25.

- `start_sensorless(mode)` `0x08056a98` (mode 1: X and/or Y, 2: Z and Z2):
  writes TCOOLTHRS (`0x08052a14`) from the configured values at
  `0x20015ad4/d8/dc/e0` (X 500, Y 520, Z 2000, Z2 2000) for the axes being
  homed, then prints every driver's TCOOLTHRS (`start-sensorless=500 0 0 0`
  for X) and `homing_threshold=` with the four SGTHRS values (+0x44: 80 80
  105 105) and four per-driver flags from a driver method (1 while armed).
  `end_sensorless` `0x08056994` writes TCOOLTHRS 0 (`0x08052a72`) and prints
  `end-sensorless=0 0 0 0` and the four thresholds.
- **X and Y** (steps 7 and 8) run `home_axis(axis)` `0x080449c0`, its own
  10-step machine (`0x20010a8c`), per axis from tables: feed `0x08066960`
  (mm/min: X 2100, Y 2100, Z 600, i.e. 35, 35, 10 mm/s), direction
  `0x08044ccc` (X -1, Y +1, Z -1), back-off `0x08044cd0` (X 10, Y 10, Z 6
  mm) and length `0x08044cdc` (X 236, Y 253, Z 250 mm):
  1. arm StallGuard (`start_sensorless`), stall watchdog `0x20010a6c` =
     500, move 1.5 x length toward the endstop (X -354, Y +379.5);
  2. on the stall: disarm, back off;
  3. arm again, move 2 x back-off toward the endstop;
  4. disarm, `at_home`, then the travel check: the second pass's distance
     against 1.5 x the back-off (`======axis: 0======pos: -10.000000,
     threshold: -15.000000=======`); beyond it, `Homing Failed` (kill).
  Then the axis's stepping mode and current are restored.
- **Z** (step 9) has an 11-step machine at `0x20010a8c+1`:
  0. clear the stop flags (`0x200156f8/f9/f4`), `endstops.enabled_globally`
     and `live_state`; on new-nozzle boards drop the probe line (PC10); move to
     X1 Y252 at 120 mm/s (soft limits stop Y at 248);
  2. arm StallGuard on Z and Z2 (`start_sensorless(2)`), stall watchdog 2000,
     move Z -375 (1.5 x 250), with the per-motor stall monitor on
     (`0x20010a59`, `0x200156f4`);
  3. disarm, back off 6 mm;
  4.-5. second pass, -12 mm, disarm;
  6. `at_home(Z)` (`echo: at_home= ...`);
  8. raise Z 6 mm at 10 mm/s (the `Z:6.01` report);
  9. alignment (sub-machine `0x2000fc14`, `0x08058070`): copy the stored
     corrections (`0x2000fc00/04`) into the running ones (`0x2000fc0c/10`),
     print `echo: z1_align=<stored z1> <stored z1>`, raise Z1 alone by it
     (Z2 held), print `echo: z2_align=<running z2> <stored z2>`, raise Z2
     alone, 10 mm/s; the reported Z does not change (`Z:6.01`, `Count
     Z:2405` after `z1_align=0.17`). While G36's auto-align runs
     (`0x2000fc08` = 1) it prints `echo: run_align closed` and moves
     nothing. Details in "G36" below;
  10. restore Z's stepping mode and current. Then main step 10 if the hotend
     is at **165 °C or more** (`0x20015718+4`), which wipes with G12 before
     probing, otherwise step 13 (probe).
- **Stall handling** in the endstop poll (`0x08045ff8`, every call while the
  monitor `0x20010a59` is on and the start-up countdown `0x20010a6c` has run
  out): each debounced DIAG state (`0x20010a61..65`: X PC14, Y PE10, Z1 PD14,
  Z2 PB10, probe PB0) is compared with its trigger level (`0x20010a5c..`),
  for the axes being homed (`0x200156f6`). Live-state bits
  (`endstops.live_state`): X 1, Y 2, Z1 4, Z2 8, probe 16.
  - X or Y: set its bit, `axis_stop(axis)` `0x0805f32c` (quick stop, flag
    `0x200156f7`, prints `X-STOPDDD!` / `Y-STOPDDD!`; `a-STOPDDD!` for all).
  - Z with the probe (`endstops.z_probe_enabled`): probe level reached: bit
    16, `axis_stop(Z)`, time to `0x20018ef0`, ` probe trigger!!`.
  - Z by StallGuard: each motor's stall sets its bit and locks that motor
    alone (`0x200156f8` Z1, `0x200156f9` Z2; the stepper skips a locked
    motor), then `0x0805f91c`: with only one locked, nothing more; with both
    (or outside dual-Z mode, `0x200156f4`), `axis_stop(Z)` (`Z-STOPDDD!`),
    locks cleared, time to `0x20018ef0`, ` trigger!!`. Then
    `echo: endstop-hitZ1=<live state> <locks Z1|Z2<<1>` (or `hitZ2`).
    Hence `endstop-hitZ2=8 2`, then `Z-STOPDDD!`, ` trigger!!`,
    `endstop-hitZ1=12 0` when Z2 stalls first.
- **Steps 10-15:**
  10. (hotend at 165 °C or more) parse `G12 M`, run the G12 wipe as a
     sub-command (resuming at 12);
  12. Z to between 2 and 250 mm at 10 mm/s, `debug:G28_NOZZLE_CLEAN`;
  13. the probe pass `z_probe_home(0)` `0x0804f710`: 1 = done, -1 = failed
     (below), otherwise call again next loop; when done, Z to at least 2 mm
     at 10 mm/s (the final `Z:2.00`);
  14. wait;
  15. restore the normal feed rates and accelerations, `endstops.enabled`
     off, feed rate back, leveling back on if it was on (`echo:current bed
     leveling state: enabled-0, valid-1, new state-1`), report the position,
     finish (`+ringbuf`, `ok`). There is no separate move to the centre: the
     probe pass already stands at X117 Y117.
  A failed probe pass (-1) counts (`0x2000ca40`); under 3 it saves Z's
  current and stepping mode again and repeats the Z stall homing (step 9);
  the third prints `echo:Homing try 3 times` and kills with `Homing Failed`
  (`0x08058260`).
- **Probe pass** `0x0804f710` (19 states at `0x20018e4c`):
  0. move to X117 Y117 (argument 0, G28) or X50 Y237 (argument 1) at the XY
     homing feed (`0x2000c15c`);
  1. arm the nozzle probe over the nozzle-board link, `probe_start`
     (`0x0804ec60`);
  3. `endstops.z_probe_enabled` and the monitor on, probe down by up to 375
     mm (`0x0804eb50`, `0x0804f668`); on the touch: ` probe trigger!!`
     (the endstop poll), Z read back from the stepper count, kept in
     `0x20018e60`, `echo: Z homing first=<z>`;
  5. lift 2 mm (`0x20018e58`) and probe again: down by up to 2 x 2 mm (2 x 4
     mm if the last touch read within 0.01 mm of zero, i.e. the probe fired
     without the nozzle moving); prints `echo_<2-0> = Z homing try:<n> Probe
     Z at:<z> diff:<previous - z> <axis z> <ms since the move began>`.
  - **Speeds, settled from the binary:** the move helper `0x0804eb50(mode,
    distance, feed)` passes the feed to the planner in mm/s, replacing
    anything within 1e-6 of 0 with 10 mm/s (`0x0804ec54/58`); the planner
    only raises it to `M205 S/T`, which are 0 on this printer. Both probe
    descents pass **1.0: 1 mm/s**; the lift between touches passes nothing:
    10 mm/s. Mode 1 (first descent) sets the planner's Z to 0 before moving,
    so `Z homing first=-3.85` is the distance travelled, not a height.
    Stock's own timings agree (`re/check_homing.py`): first touch 3.85 mm at
    1 mm/s within the 4.0 s after `probe_start`; the second touch's printed
    2157 ms (the helper restarts that clock, so it is the descent alone) is
    2.01 mm at 1 mm/s (about 2020 ms) plus about 137 ms for the probe's
    trigger confirmation over the nozzle-board link; at 2 mm/s it would be
    about 1.0 s.
  - the touch **agrees when it is within 0.05 mm of the previous one**
    (`0x0805007c`): then `at_home`, report, and the pass returns 1 (G28 step
    13 raises Z to 2 mm). Otherwise that touch becomes the reference, the
    probe is re-armed over the nozzle-board link, and it touches again; after
    **5 touches** (`0x20018e5c`) without agreement it prints `echo_<2-0> =
    HOME_Mult_det: num:5 ...` and fails (-1), which G28 counts as one failed
    attempt (three give `Homing try 3 times`);
  - `0x0804ef70`, the **"move up and try again"** helper
    (`echo_<2-0> = move up and try again: ...`): lift by the given amount
    when it is between 0.2 and 2.5 mm, then up to 6 moves around the probe
    point at a random radius of 5-28 mm and random turns of 25-44 degrees
    (`rand()`), clamped to X -1..235 and Y -5..248, at 150 mm/s, and back.
    It looks meant to shake debris off the nozzle; `echo: random_movexy
    err=%d` if a move fails. Other failures print `probe: homeaxis signal
    error!` or `echo: Z homing first err= ...`.

Three failed attempts end in `echo:Homing try 3 times` and `Homing Failed`
(kill). The `pin name is invalid` lines between them are a null-pointer bug
in stock's SoftwareSerial, one per TMC register **read** (see "`pin name is
invalid`" below).

## G36: dual-Z alignment (state command 7, `0x08059758`), read 2026-12-18

Settings and state:

| Address | What |
|---|---|
| `0x2000fc00`, `0x2000fc04` | Stored Z1, Z2 corrections (mm). Saved with the settings (record `+0x324`, `+0x328`, before the TCOOLTHRS values; save `0x08053fce`, load `0x080544f8`), 0 after `M502` (`0x08054842`). `M503` prints `; anker anlign:`, `  z1:%3.2f`, `  z2:%3.2f` right after `M900 K` (`0x08055040`). This printer: z1 0.17, z2 0.00 |
| `0x2000fc0c`, `0x2000fc10` | Running Z1, Z2 values: set from the stored ones by every G28, changed by G36 `L`/`F`/`S` and the auto-align |
| `0x2000fc08` | 1 while the auto-align runs (G28 then prints `run_align closed`); left at 1 if it ends without "anlign ok" |
| `0x2000fc18` | Auto-align: state byte, `+2` attempt counter, `+4` tolerance, `+8`/`+c` the two readings, `+0x10` their difference, `+0x14` the saved command text, `+0x18` leveling state |
| `0x20018eb8..c4` | The two probe points (x, y, x, y) |
| `0x200156f4`, `f8`, `f9` | Dual-Z mode on, Z1 locked, Z2 locked |

**Command** (outer steps at `0x2000c914+0xac`): step 0 waits for motion to
end; step 1 tests the letters **in this order**: `L`, `F`, `A`, `B`, `S`,
`T`, none. A letter without a number counts as 0.

- `L<v>`: running z1 += v, Z1 alone moves up by v (Z2 locked) at 10 mm/s;
  `F<v>`: the same for Z2. `A<v>`/`B<v>`: the same moves, nothing kept. Then
  step 7: wait, unlock, finish (`ok`). None of them changes the stored
  values, so nothing here can set what G28 applies.
- `S`: running values to 0. `T`: prints ` Z1_value:%3.2f Z2_value:%3.2f\r\n`.
  **Neither finishes** (stock bug 8, `firmware/docs/marlin/stock-bugs.md`).
- No letter: the auto-align (step 6, 11 sub-states at `0x2000fc18`):
  0. set `0x2000fc08`; tolerance **0.09 mm** on the old nozzle board,
     0.08 on the new (`0x20010194`); points (10, 110) and (225, 110);
     running values and counter to 0;
  1. save the command text, run `G28` as a sub-command (`0x0805d284(4, 6)`);
  2. wait; leveling off (state kept, `0x20010071`); restore the command text;
  3. Z up 1 mm; on the new nozzle board a point-type frame; wait 100 ms;
  4. probe point 1 (`0x0805d364`, below); outside -15..15: `ok`,
     `Error:z1 is nan error!`, `Error:Probing Failed`, kill;
  5. Z up 1 mm, wait 100 ms; 6. probe point 2 (`z2 is nan error!`);
  7. print `echo:z1:%3.2f z2:%3.2f \r\n`; difference d = |z1 - z2|:
     over **2 mm**: `ok`, `Error:Adjustment range over 2mm!!`, `Error:Probing
     Failed`, kill. Within the tolerance: stored = running, clear
     `0x2000fc08`, `echo:anlign ok!`, `anker_align.eeprom_z1_value: %f` and
     `..._z2_value` (on port 0), go to 9. Otherwise raise the higher side's
     motor alone by **d x 334 / 215** (`SCREW_DISTANCE` over the point
     spacing), add it to its running value, print
     `echo:z1(%3.2f)>z2(%3.2f) liftHeight =%f` (or `z2(...)>z1(...)`);
  8. wait, unlock; both points 3 mm further back in Y; on the 9th attempt
     (counter 8) with d still over the tolerance: `echo:Please check the
     Z-axis limit!` and running values to 0, then if d <= 0.1
     `echo:anlign ok!` (stored values not updated); if `0x2000fc08` was
     cleared: `echo:anker_align stop!`, Z to between 2 and 250 mm at 10
     mm/s, finish. Otherwise the next attempt (state 3) while the counter
     is under **9**, else 9;
  9. stock's G28 probe pass at X117 Y117 (`0x0804f710(0)`), `echo: probing Z
     failed.` on -1;
  10. leveling back on if it was, Z to between 2 and 250 mm at 10 mm/s,
     finish.

Against the GPL (V3.0.75, `anker_align.cpp`): 9 attempts, not 6; no `M500`
at the end (the stored values only reach the settings with a later `M500`);
a centre probe pass after success; the `liftHeight` lines and the 2 mm check
after printing. Tolerances, points, 1 mm rise, 334 mm and the 3 mm step
match.

**Probe at point** (`0x0805d364(out, 3, 0, x, y)`, shared with G29, G30 and
M48; outer state `0x20018f00`, inner `0x20018e54`), partly read:
point outside X/Y 10..225 (or the bed limits): NaN at once; otherwise move
there at the XY homing feed (`0x2000c15c`); old nozzle board: PC10 low; the
inner 11-state probe (`FAST`/`SLOW` `Probe fail! - No trigger.`,
`echo_<%d-%X> = num:%d Probe Z:...`, `Mult_det`, `move up and try again`,
`random_movexy`) leaves the reading in `0x20018f04`; outside -15..15 it lifts
2 mm at 40 mm/s, prints and retries, up to 3 times; returns 1 with the
reading or -1 with NaN. The inner machine is item 5 of the inventory.

**Port:** `feature/anker/align_core` (host-tested, `tests/align_test.cpp`)
and `anker_align` (`ANKER_ANLIGN`): the stored values with the settings
and `M503`, G28's hand-off, G36 `L`/`F`/`A`/`B`/`S`/`T` (`S` and `T`
finish). G36 without letters answers `echo:G36 auto-align is not ported
yet` until the probe-at-point is ported.

## Probe arm and touch (read 2026-12-13)

**Arm, `probe_start` `0x0804ec60`** (state `0x20018e50`; returns 0 busy,
1 armed, -1 failed):

0. note the time (`0x20018e68`).
1. wait **600 ms**, print `probe_start\r\n`. New board (type 0,
   `0x20010194`): go to 2. Otherwise: queue a frame of type 0x21 carrying
   the `M3020 V` value (`0x2000c030`, 800 at start-up, set by `M3020`
   `0x08047e92` and by the settings load `0x0804ce02`) on port 1, the
   nozzle UART (UART4; port records are 0xad0 bytes from `0x2000db4c`,
   queue at `+0xa24`); old board (type 1): **PC10 low** (GPIOC BSRR
   `0x04000000`); go to 3.
2. new board: inner states `0x20018e52`: every 50 ms, up to 2000 ms, wait
   for the nozzle board's answer (`0x2000c130+16`): `echo: Comm-ack: %dms,
   Type=%d query=%d` and armed, or `echo: Comm-timeout=%d query=%d` and -1;
   a shake (`0x0804ef70`, 2.0) in between.
3. old board: if the hold flag `0x2000ffed` is set, keep PC10 low until
   500 ms have passed; then **PC10 high**, armed. G28 clears the flag
   (`0x08057a8a`), so during homing the low lasts one main-loop pass; G29
   sets it for some points (`0x08058c4e`).

PC10 is shared: UART4 TX while a text command goes to the old board, and the
probe control line (GPL `PROVE_CONTROL_PIN`) otherwise. After a command
stock resets UART4 (`APB1RSTR` bit 19), waits 10 ms and makes PC10 a GPIO
output, low (`0x08048b70`..`0x08048bd0`, also `0x08048746`). G28 drives it
low at its start on the old board (`0x08057a52`). So on the old board the
**rising edge of PC10 arms the probe**, and the M3020 frame is queued while
PC10 is a GPIO, so it does not leave the pin then.

**Touch, monitor `0x0804f668`**: -1 with ` probe timeout!!\r\n` and
`0x0805f32c(2)` when 8000 ms have passed since the descent began
(`0x20018eec`; GPL `ANKER_PROBE_TIMEOUT 8000`); 2 when `0x2000ffec` is set
(set only for a touch read within ±0.01 mm of zero, `0x0804fe38`); 1 when
the planner queue is empty (the move ended: stopped by the probe endstop on
PB0, or ran out); 0 while moving. Before that, for the **new board only**,
`0x0804f348` confirms a touch by sampling PB0 50 times over 50 ms (more than
40 high) with a 410 ms acknowledgement window (GPL `PROBE_ACK_TIMEROUT`);
the old board skips it.

So in V3.1.25's G28, PC10 is low from G28's start until the first arm, then
high; before each later touch it stays high through the 600 ms wait and
drops for **one main-loop pass** only. The GPL (V3.0.75) instead holds it
low for 500 ms (100 ms in one mode) before every descent; V3.1.25 keeps
those numbers as the optional hold above, and its G28 switches the hold
off. The endstop and probe poll `0x08045ff8` runs from timer 6 at 100 Hz
(`0x080613ce`, rate `0x080616a8`), not from the main loop, so nothing in
the binary or the captures gives the length of a main-loop pass.

The port (`feature/anker/anker_homing`, old board) follows V3.1.25's shape:
PC10 low at G28's start, 600 ms wait with PC10 as it is, `probe_start`, a
low pulse of `ANKER_PROBE_ARM_LOW_MS` (10 ms, standing in for the unknown
pass), PC10 high, descent; the Z_MIN_PROBE endstop (PB0) ends it; 8000 ms
timeout. The new board's arm is not bound (it fails the arm). Open: the
pulse length, settled at the printer (`tests/hardware/homing-measurements.md`
#9).

## `pin name is invalid` (read 2026-12-13, emulated with `emu_tmc_read.py`)

**A bug in the stock firmware**, listed as #1 in
`firmware/docs/marlin/stock-bugs.md` (full write-up, address table, open
question). Summary:


One line per TMC register read, none per write: `start_sensorless` does one
read and two writes per armed driver (one line), `homing_threshold` with the
StealthChop flags reads GCONF on four drivers (four lines). M503 and G28 are
full of them for that reason.

All five drivers use single-wire SoftwareSerial, built by `0x080444ee` with
`0x08053834(obj, pin, pin)`: X PC13, Y PE9, Z PD7, Z2 PE0, E0 PC12 (as the
GPL pins file), no hardware serial (`+48` = 0), no serial switch (`+60` = 0).
The pins are valid and are not changed later.

The bug: a read (`0x080534b0`) starts with `listen(this)` (`0x08053248`),
which calls `stopListening(active_listener)` (`0x08052f30`) **without
checking for NULL**; upstream STM32duino has `if (active_listener !=
nullptr)`. After the previous read ended, `active_listener` is NULL, so
`stopListening(NULL)` runs: its `active_listener == this` test passes
(NULL == NULL), it reads `this->flags` from address `0x10` and `this->tx_pin`
from address `0x08`, i.e. from the vector table mapped at address 0, which is
**boot1's** (`0x08000000`; neither boot2 nor the app remaps memory). Then:

1. it writes GPIO BSRR for that "pin" (`0x08052f8a`), **before** any check:
   port = bits 16-20 of the word at `0x08` (0 for a `0x0800xxxx` address, so
   GPIOA), value = (bit 1 of the byte at `0x10` ? `0x10000` : `1`) << (word &
   31);
2. `pin_mode(pin, 3)` (`0x0805ff0c`) rejects it (pin > 15) and prints the line.

What the capture proves about boot1's vector table: the byte at `0x10` has
bit 2 set (otherwise nothing is called) and the word at `0x08` has bit 4 set
in its low 5 bits (otherwise the pin is valid and stock silently turns a
GPIOA pin into an input; emulated). What it does not prove is bit 1 of the
byte at `0x10`: if set, the BSRR write is 0 and harmless; if clear, **every
TMC read drives one GPIOA pin low**, pin = (word at `0x08` & 31) − 16, an odd
number since handler addresses are odd. The board's only odd GPIOA outputs
are PA7 (`MOTOR_EN`, which would fit "stock leaves PA7 low") and PA15
(`E0_DIR`). Settling it needs boot1's first 32 bytes (open; a read-only
memory read from the port once it is flashed, `AT-THE-PRINTER.md`).

The port uses STM32duino's SoftwareSerial, which has the NULL check, so it
never reads address 0, never makes the stray write and never prints the
line (`replacement-firmware.md`, "Fix"; `tests/run.sh` fails if the string
appears in the port).

## Other strings V3.1.25 prints differently from V3.0.75

- `pack dissymmetry,statics:%dcmd_cnt:%d` (no space before `cmd_cnt`)
- `Home %s%s%s First` (e.g. `echo:Home XY First`)
- `echo:E%d Flow: %d%%`, `Deal %s` (the `Deal M104` line)
- `%c-STOPDDD!` (axis letter; `a-STOPDDD!` after `M2024`)
- `echo: DEBUG:%d %d %d %d %d %d endstop:%d %d %d %d %d %d %d`
- No `//action:`, `Cap:` or `FIRMWARE_NAME` strings at all (no host actions,
  no `M115` report).

## Defaults read from the binary

| Setting | V3.1.25 | V3.0.75 source |
|---|---|---|
| `DEFAULT_AXIS_STEPS_PER_UNIT` | 128, 128, 400, 1312 (table at `0x08068168`) | same |
| `DEFAULT_MAX_FEEDRATE` | 250, 250, 50, **60** | 250, 250, 50, 300 |
| `DEFAULT_MAX_ACCELERATION` | 2500, 2500, 100, 2500 | same |
| Junction deviation | **used**, default 0.01 (`0x3C23D70A`) | classic jerk |
| `M205` report | `M205 B%3.2f S%3.2f T%3.2f J%3.2f R%3.4f` (R is an Anker value at `0x20010aa4+0x24`, 0.5 on the printer) | no R |
| `BLOCK_BUFFER_SIZE` | **128** | 32 |
| `BUFSIZE` / `MAX_CMD_SIZE` | **200** / **96** | 512 / 64 |

## Temperature safety layer (ANKER_TEMP_WATCH), read 2026-12-12

Ported from this reading, not from the GPL source, which differs in almost
every threshold and message. Port: `feature/anker/temp_watch_core.*` (logic,
host-tested) and `temp_watch.*` (Marlin binding); simulator:
`firmware/tests/fakes/marlin_sim_temps.go`. Both are checked against the
printer's own log (`firmware/reference/captures/marlin/temp_watch_lines.txt`:
150 cooling lines and a heat-up, byte for byte).

### Where it runs

`manage_heater` (`0x08050b88`), once per new reading. Readings: the ADC
state machine (`0x08044f0c`) takes one sample of both sensors every 10 ticks
of the 1 kHz temperature interrupt and finishes a reading after 8 samples, so
**a reading every 80 ms** (OVERSAMPLENR 8, as Marlin 2.0.x; 2.1.3 uses 16, a
reading every 160 ms, so the port sets 8). Counts below are readings.

`marlin_state` is `0x20018e0c` (0 initializing: only the watchdog is fed;
`>= 3` running). The heaters are driven by **hardware timer PWM** (`0x08060250`
writes the compare register of PE5 / PB15 from a 3-entry pin table at
`0x20005184`, 255 steps; it prints `not is pwm pin` / `pin name is invalid`
for other pins, the source of that stock noise). The port keeps Marlin's
software PWM: same duty cycle, lower switching frequency.

Order in one reading (old nozzle board; mode word `0x200153b0+0x70`, part of
the EEPROM image, is forced to 1200 on load and save, so the other branches
are not reached):

1. PID and PWM. Hotend PWM is 0 below `temp_range.mintemp` or above maxtemp;
   bed 0 above 110 or below 5.
2. Shock check (old board only), below.
3. Hotend once-a-second checks `0x08051f84` (old board only).
4. Bed once-a-second checks `0x08051cb4`.
5. Hotend runaway `0x080504cc(tr[0], 0, period 20 (50 with the new board), hysteresis 4)`.
6. Range counters `0x08051a58`.
7. Heater-on-while-off watch, once a second, unless new main board with new nozzle board.
8. Hotend error code set: report and halt (`0x080506ac(0, code)`).
9. Bed runaway `(tr[1], 1, 60, 2)`; bed error code set: report and halt.
10. Extruder fan PE13: every 2500 ms, on at 50 °C (Marlin's auto fan).

Error codes live in `0x2001577c[2]` (hotend, bed); checks only set them.

### Thermal runaway `0x080504cc`

State struct `{cnt u32, timer, state u8, running float}` at `0x20015784` +16
per heater. On a target change: `running = target`, state = target > 0 ? 1 : 0.

- 0 inactive: `cnt = 0`.
- 1 first heating: once `current >= running`: timer = now + 3000, state 2,
  print `=============enter prestable state`.
- 2 prestable: if `current < running - hyst`: `cnt++`, back to 1, print
  `TempErrorCode:1002` (bed 1013) and `tr_state error: fallback, cnt %d, id %d,
  cur %f, tar %f`; else after the 3 s: state 3, print `===========enter stable state`.
- 3 stable: while `current >= running - hyst`, timer = now + period; once the
  timer passes, state 4.
- 4 runaway: error code 8, print `==============enter runaway state`.

### Shock (inline, `0x08050dc0`..)

Statics `0x20010064..0x20010070`. In step 0, 20 readings in a row within
±3 °C of a non-zero target start it (`=========hotend: shock start: cur %.2f,
tar %d`). In step 1 a target change returns to step 0; a reading more than
15 °C away counts (`========hotend: shock error: cnt %d, cur %.2f, tar %.2f,
last %.2f`), and from the 50th count on each one adds to a never-reset
`temp_error_count` (`========hotend: shock error: temp_error_count %d`), the
fifth sets code 9; 20 good readings reset the count. (V3.0.75 instead turned
the heater off for 3 s.)

### Hotend once a second `0x08051f84(now, target, (int)celsius)`

Timer `0x200157b4`, `now - timer >= 0`, then `timer = now + 1000` (with 80 ms
readings: every 1040 ms).

- Segmented heating, while `cur >= 100`, `target >= 100` and `cur <= target - 11`:
  each rise of 4 °C (3 above 240, 2 above 270) must take under 6 s; else
  `%s: segment error: cnt %d, last %.2f, cur %.2f, tar %.2f, total_time %d`
  ("hotend"), the 4th sets code 10. More than 105 s of segments in all
  (+0.5 s per °C of target above 260): code 10 and `%s: segment total_time
  error: total_time %d`.
- Two watches, armed by M104 with target 0: after 20 s (60 s) the watch target
  becomes `cur + 5` (`+ 40`) while `target - 4 > cur + 5` (`+ 40`); a check
  later below that watch target, with the watch target under the target,
  prints `check_heating_increase error %d, %d, %d, %d` (count, cur, target,
  watch target) and sets code 12 (both watches; 13 is never raised for the
  hotend).
- Slide window (own timer `0x200157ac`), while `target >= 1` and `target - 4 > cur`:
  20 one-second entries; each tick with a full window the temperature must be
  5 °C above the oldest entry, 5 failures in a row (`hotend: slide_window
  error: cnt %d, pre %3.1f, cur %d`) set code 14. When the new index is 1 mod
  15 it prints `echo: hotendtemp count %d, crr1 %d, cur %.2f` (window length,
  which runs 20/21 once full; current; oldest entry).

### Bed once a second `0x08051cb4`

Watch: 150 s, +2 °C, code 13 (`check_heating_increase error ...`). Slide:
150 entries, 2 °C, 37 failures, code 14 (`bed: slide_window error: ...`),
report `echo: bedtemp count %d, crr1 %d, cur %.1f`. M140 caps the target at
100 and arms the watch the same way.

### Range counters `0x08051a58` (20 readings in a row)

| Check | Code | Prints |
|---|---|---|
| hotend `>= maxtemp` (275; 315 for hotend type 1, set by an M-code at `0x0804b4be`) | 2 | `hotend: maxtemp error: cnt %d, cur %.2f, maxtemp %d` each reading |
| hotend `>= 712.9` (shorted; old board only) | 2 | - |
| hotend `<= 0.1` (open; old board only, heater on or not) | 1 | - |
| bed `> 110` | 2 | `bed: maxtemp error: cnt %d, cur %.2f, maxtemp %d` each reading |
| bed `>= 299.9` | 2 | - |
| bed `<= -14.9` | 1 | - |

712.9/0.1 and 299.9/-14.9 are the ends of the hotend and bed thermistor
tables, so these catch shorted and open sensors. They replace Marlin's raw
MAXTEMP/MINTEMP checks.

### Heater on while switched off (inline 1 s block, `0x0805110e`..)

`(millis - timeout) > 1000`. While no fault is latched: PB12 to its "on"
level once (`hw_ver ? HIGH : LOW`), then:
- hotend `0x08055710` (old board): window `cur > 80`, `target <= 29`,
  `cur > target + 30`. The first reading in the window takes the base; each
  check at least 3 °C above the base counts, else the count resets (the base
  stays). Prints `=============hotend: err_count: %d, cur_temp: %f,
  target_temp: %f, base_temp: %f` every check in the window (so every second
  while a hot nozzle cools with no target; the target is passed as an int to
  `%f`, which prints `0.000000` for 0). Count >= 16, 30 °C above base and
  below maxtemp: flag `|= 0x5A00`, `============set hot watch error`, stage two.
- bed `0x080555b4` (revision 0): window `cur > 50`, `target <= 29`,
  `cur > target + 20`; prints `bed: err_count: ...` only when counting;
  count >= 16, below 110, 10 °C above base: latch.

While latched (flag `0x5A00` in the high byte, `0x20010022`, saved with the
settings): every second all heaters off, PB12 to `hw_ver ? LOW : HIGH`,
nozzle board off; every 5 s `=======5=====enter temp error`, then ten times
`======10====temp_watch_error_flag: %#x` and the board pair line
(`==========OLD_MOTIONBOARD_OLD_NOZZLE`, `OLD_MOTIONBOARD_NEW_NOZZLE`,
`NEW_MOTIONBOAR_OLD_NOZZLE`) with the Demage lines, then `heater off and
nozzle power off!`. Stage two `0x08055ae0` / `0x080558a0`: 20 s (bed 30 s)
of `time_count=` lines; still rising (30 °C hotend, 3 °C bed, below maxtemp)
means both MOSFETs (`0x02` / `0x20`, settings saved), else one (`0x01` /
`0x10`); then every 5 s the flag and `TempErrorCode:1001\r\nError:Demage:2
hotend` (1000 / Demage:1), or for the bed `Error:Demage:2 bed` and
`tenp watch error: 1012` (sic; 1011 / Demage:1). M104/M109/M140/M190
(`0x0804e4dc`, `0x0804e658`) do nothing while latched with the old board.
M502 clears the flag.

### Error report `0x080506ac(heater, code)`

| Code | Hotend line | Bed line | Serial / LCD message |
|---|---|---|---|
| 1 | `TempErrorCode:1004` | `1015` | `MINTEMP triggered` / `Err: MINTEMP` |
| 2 | `1003` | `1014` | `MAXTEMP triggered` / `Err: MAXTEMP` |
| 3, 4, 5, 6, 7 | `1005`, `1006`, `1002`, `1020`, `1021` | `1015`, `1016`, `1013`, `XXXX`, `XXXX` | `Heating failed` / `THERMAL RUNAWAY` |
| 8 | `1007` | `1017` | same |
| 9 | `1009` | `1019` | same |
| 10, 11 | `1010` | none | `Heating failed` / `Heating Failed` |
| 12 | `hotend: watch error` + `1005` | `bed: watch error` + `1015` | same |
| 13 | `hotend: anker watch error` + `1006` | `bed: watch error` + `1016` | same |
| 14 | `1008` | `1018` | same |

Then, while running, `Error:%s %s %s` (serial message, `, system stopped!
Heater_ID: `, `E0` or `bed`), so `Error:Heating failed , system stopped!
Heater_ID:  E0`; on a revision-1 board nozzle power off and `temp error power
off`; heaters off; `kill(lcd)`: `echo:<lcd>`, `<lcd>`, `Error:Printer halted.
kill() called!`. `minkill` (`0x08046cdc`) then feeds the watchdog forever:
the board stays halted until power-cycled, as after M112.

### ADC filter (ANKER_TEMP_ADC_FILTER, in `0x08044f0c`)

Per reading it keeps the min and max sample; if they differ by 101 counts or
more, the reading is replaced by the last accepted one, which starts at 0. On
the printer the first bed reading after boot is rejected, so stock prints
`bed: maxtemp error: cnt 1, cur 300.00, maxtemp 110` at every boot (raw 0 is
300 °C). A sensor that stays noisy keeps the last good value forever, hiding
it from every check, so the port does not have this filter.

### Board revision and other start-up

`setup()` (`0x080614c2`): PD10 (OCI latch clear) low for 1 ms, then high;
PC6 input with pull-down, 10 ms, `hw_ver = PC6` (`0x20010191`), printed on
the link as `hw_ver = %d` right after `start`. **This printer: `hw_ver = 0`**
(maker_app log at every boot; the main board reports `V8111_MAIN_V0.5`).
The HAL start-up also sets PD10 high, PA7 (motor enable) low and PC2 (heater
enable) high, and configures PB12 as an output, low.

M104/M109 print `Deal M104` / `Deal M109` (`Deal %s`) after the target
extruder check and set the target to at most maxtemp - 15.

## Power switches (PA7 `MOTOR_EN`, PC2 `HEATER_EN`), read 2026-12-13

Pins are passed to the helpers as `(port << 16) | number` (PA7 = 7, PC2 =
`0x20002`); `0x0805ff0c(pin, 3)` makes a pin an output. Every write to
either pin in V3.1.25:

| Where | What |
|---|---|
| start-up, `0x08060d70` | PA7 output, **low** (GPIOA BSRR `0x800000`); PC2 output, **high** (GPIOC BSRR `4`); PD10 high in the same block |
| M17 without X/Y/Z/E, `0x0804caf6` (case at `0x0804a076`, axis test at `0x0804b728`) | PA7 high, 100 ms (`0x08044714`), then the driver enables low (PE3, PE4, PE7, PD2, PD3, PA8) |
| `0x080469e0` (M18/M84 without axes at `0x0805d01e`; kill with the steppers off at `0x08046d1a`) | driver enables high, axis-enabled flags cleared, 100 ms, PA7 low |

Nothing else touches them: moves and homing never raise PA7, and **stock
never switches PC2 off**, not even on a heater fault (faults cut the nozzle
board's supply, PC5, on `hw_ver` 1 boards only; see "Error report"). This is
the GPL source's `enable_all_steppers` / `disable_all_steppers` and its
`HANDSHAKE 0` start-up, unchanged.

Open: what PA7 does on this board. The app never sends a bare M17 (only
`M17 E`, which leaves PA7 alone; its binary does contain `M17` and `M84`),
yet homing works with PA7 low since boot. So on `V8111_MAIN_V0.5` either PA7
is not needed to power the drivers, or its sense is inverted. The port
copies stock's writes exactly, so it behaves the same either way. A third
possibility: stock bug #1 (`stock-bugs.md`) may drive PA7 low on every TMC
read, undoing an M17. It is
settled without opening the printer: stock itself drives PA7 high on a
bare M17, so moves made after one, measured with gap gauges, show whether
the motors still step (`marlin/tests/hardware/homing-measurements.md`, #8).

## Nozzle board (read 2026-12-12, functions `0x08047ca4`..`0x08049714`)

- Two board types share UART4 (PC10/PC11, 115200). Type flag `0x20010194`:
  0 = new (STM32 nozzle, binary GCP protocol, heats the hotend itself),
  1 = old (STM8S, text protocol, hotend heater and thermistor on the main
  board). It is set to old when no GCP message arrives within 2 s during the
  first 5 s (`0x0806320e`). **This printer is old type** (nozzle SW 2.0.3:
  `M3004` answers from the text channel, `M3011 S1` shows no GCP version).
- Old type = GPL `anker_nozzle_board.cpp`; V3.1.25's struct at `0x2000fc34`
  matches it field for field. Same text commands (`<cmd> *<crc8>\n`, poly
  0x07), same 12-entry reply table (`0x080668b8`), same TX steps. Changes:
  `power_reset` prints `echo: nozzle_board power_reset\n`; `serial_begin`
  waits a fixed 50 ms; heartbeat recovery saves settings, prints
  `echo:M3003 V%d`, re-queues `M3003 <n>` + `M3010`, power-resets; new
  `0x08048ca0` sends `M3510\r\n` three times 30 ms apart (callers unread).
  Heartbeat supervision needs SW >= 2.0.5, so it is off on this printer.
- New type = GPL `uart_nozzle_rx.cpp` (GCP). Changes: cmd 0x37 prints the
  nozzle MCU reset cause ("hotend: power on reset", ...); 0x22 carries two
  more fields; 0x20 writes the hotend temperature directly.
- PE5 (`HEATER_0_PIN`, open drain, inverting): LOW = heater on (old type) or
  nozzle 24 V on (new type). GPL starts with type = new, so the PWM ISR leaves
  PE5 alone for the first ~2 s; on a hw_ver=1 board the init level is LOW.
  The port will hold PE5 HIGH (off) until the type is known.
- The GCP parser (`0x08048908`) has no bound on content length; the port
  bounds it.
- Print helpers: `0x08052e82(port, fmt, ...)` and `0x08052db0` (the same,
  then a 5 ms wait); port 0 = Linux link, 1 = nozzle UART, 2 = debug UART.
  `0x08043b64(fmt, ...)` prints to port 0; `0x08052ed8(fmt, ...)` to the port
  of the current command.
- Old board decided (`0x0806320e`): no GCP frame, `millis() <= 4999` and more
  than 2000 ms since the link started. Stock then (if the flag `0x200153a4`
  is set) resets the probe Z offset and saves (`Settings reset, cueent probe
  offset z: %f`), prints `echo:Probe Offset Z%3.2f` and `nozzle->stm8s,
  start_ms = %d, now = %d` (logged: `start_ms = 2362, now = 4363`). Not in
  the port yet: it belongs with the probe offset (inventory item 5).

## Open

Nothing from the 2026-12-12 list. Settled that day:

- the 24-entry table (`0x08066144`) is the state-command table; `marlin_state`
  4 is set by G28 and G36, 5 by G29; the `echo: DEBUG:` fields;
- a frame holding only `M420` acknowledges after M420 has run (the
  printer's log);
- **G4 does not hang.** Timed live on 2026-12-12
  (`firmware/reference/captures/marlin/dwell_timing_2026-12-12.txt`): P500
  to P3000, S0 and S3 all end on time, also with 100 commands queued behind,
  a query during, or a stop before. The 2026-12-11 "never ends" came from
  listen windows shorter than the dwells (the acknowledgements arrived in
  the next step's block) and from a run through a USB hub;
- the G28 transcript and the DEBUG homing flags (section above).
