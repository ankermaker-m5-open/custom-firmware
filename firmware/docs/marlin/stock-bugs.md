# Bugs in the stock Marlin firmware (V3.1.25)

Defects found in Anker's stock Marlin for the M5 (`boost_firmware.bin`
V3.1.25, app at `0x08040000`), each with where it happens, why, what it does,
how it was established, and what the replacement firmware does instead.
Addresses are V3.1.25's. The decoded binary is the source of truth; Anker's
GPL source (V3.0.75) is only a guide.

Behaviour changes for the replacement are tracked in `replacement-firmware.md`
("Fix"); this file is the record of *why* each one is a bug.

| # | Bug | Effect | Status |
|---|---|---|---|
| 1 | SoftwareSerial `stopListening(NULL)` on every TMC read | `pin name is invalid` spam; a stray GPIOA write that may drive PA7 or PA15 low | Traced and emulated; one open value (boot1's vectors) |
| 2 | `M2024` waits for the running long command | Stop is late by a whole dwell, homing or heat-up | Live-measured |
| 3 | ADC sample filter seeded with 0 | `bed: maxtemp error` line on every boot; a noisy sensor freezes at its last good value, hidden from the checks | Decoded |
| 4 | Frame timeout reported only when the next byte arrives | Late error report | Observed on the link |
| 5 | Non-hex checksum read as `0000` | None in practice (the CRC check still fails) | Observed on the link |
| 6 | Cooling line prints the target temperature through an int | Wrong text for non-zero targets | Decoded |
| 7 | Latched heater fault is only re-applied once a second | A heater could come on between checks | Decoded |
| 8 | `G36 S` and `G36 T` never finish | The command stays running; `T` prints on every pass; a later command can turn it into a full auto-align (G28 and probing) | Decoded, not run (unsafe to try on stock) |

---

## 1. SoftwareSerial dereferences NULL on every TMC register read

### What you see

`pin name is invalid` on the link, once for every TMC2209 register **read**
and never for a write. G28 prints dozens (`firmware/tests/fakes/stock/g28.txt`),
and so does `M503`. The counts match exactly: `start_sensorless`
(`0x08056a98`) does one read and two writes per armed driver and is preceded
by one line; `homing_threshold` with the StealthChop flags reads GCONF on four
drivers and is preceded by four lines.

### Where it happens

| Address | What |
|---|---|
| `0x080444ee` | Constructs the five drivers: `0x08053834(obj, pin, pin)`, single-wire SoftwareSerial on X PC13, Y PE9, Z PD7, Z2 PE0, E0 PC12 (same as the GPL pins file). Hardware serial `+48` = 0, serial switch `+60` = 0. The pins are valid and never changed later |
| `0x080534b0` | `TMC2208Stepper::read()` (vtable slot 1 of `0x08066b18` and siblings). Starts with `listen()` at `0x0805353e` |
| `0x08053248` | `SoftwareSerial::listen()`: if `active_listener` (`0x2000fbc0`) is not `this`, calls `stopListening(active_listener)` at `0x0805326c` **without checking for NULL** |
| `0x08052f30` | `SoftwareSerial::stopListening()`: `if (active_listener == this)` passes for NULL == NULL; reads `this->flags` at `0x08052f52` (address `0x10`) and `this->tx_pin` at `0x08052f66` (address `0x08`) |
| `0x08052f8a` | Writes GPIO BSRR for that "pin", **before** any check |
| `0x08052f8e` → `0x0805ff0c` | `pin_mode(pin, 3)`: rejects the pin (`pin & 31 > 15` or port >= 9) and prints `pin name is invalid` at `0x0805ff58` (string `0x08069b20`) |
| `0x08053668` | The read ends with `stopListening(this)`, which sets `active_listener` back to NULL, so the next read hits the bug again |

### Why it happens

Upstream STM32duino's `SoftwareSerial::listen()` has
`if (active_listener != nullptr) active_listener->stopListening();`. Stock's
build calls it unconditionally. Between TMC reads nothing is listening, so
each read calls `stopListening()` on NULL. Its fields are then read from the
bottom of the address space. On this STM32F4 address 0 is an alias of
`0x08000000`, **boot1's vector table** (neither boot2 nor the app remaps
memory: no write to `SYSCFG_MEMRMP` `0x40013800` in either). So the "TX pin"
is boot1's NMI handler address (word at `0x08`) and the "flags" are the low
byte of its MemManage handler address (byte at `0x10`).

### What it does

1. GPIO BSRR write (`0x08052f8a`): port = bits 16-20 of the word at `0x08`
   (0 for a `0x0800xxxx` address, so GPIOA); value = (bit 1 of the byte at
   `0x10` ? `0x10000` : `1`) << (word & 31).
2. `pin_mode` rejects the pin and prints the line.

What the capture proves about boot1's two words:

- The byte at `0x10` has bit 2 set; otherwise `stopListening` skips the pin
  code and nothing prints.
- The word at `0x08` has `word & 31` > 15; otherwise the pin is valid and
  stock silently reconfigures a GPIOA pin as input with no line (emulated).

What it does not prove is **bit 1 of the byte at `0x10`**:

- set: the BSRR value is `0x10000 << n` with n >= 16, i.e. 0; nothing changes;
- clear: the value is `1 << n`, which **drives GPIOA pin n − 16 low on every
  TMC read**. Handler addresses are odd, so n − 16 is odd. The board's only
  odd GPIOA outputs are **PA7 (`MOTOR_EN`)** and **PA15 (`E0_DIR`)**; pins in
  alternate-function mode (SWD, UART) ignore BSRR. PA7 would fit the open
  question of why stock leaves PA7 low from boot (`marlin/re/notes.md`,
  "Power switches"). PA15 would mean the extruder direction is forced low by
  any TMC read during extrusion.

### How it was established

- Static decode of the functions above (2026-12-13).
- Emulation: `marlin/re/emu_tmc_read.py` runs stock's own constructor and one
  TMC read in Unicorn, with start-up RAM decompressed from the binary. It logs
  the two null-page reads, the GPIOA BSRR write, the rejected `pin_mode`, the
  print, and then the real datagram (`05 00 00 48`) bit-banged on PC13. The
  two boot1 words are inputs (`emu_tmc_read.py X 0 <word@0x08> <word@0x10>`).
- The line counts in every capture match one per read.

### Open

boot1's first 32 bytes, which settle whether PA7 or PA15 is being driven
low. boot1 is not in any Anker update file (those carry boot2 and the app). A
read-only memory read from the replacement firmware once it is flashed gives
them without opening the printer (`AT-THE-PRINTER.md`).

### Replacement firmware

Uses STM32duino's SoftwareSerial, which has the NULL check: no read of
address 0, no stray GPIO write, no line. `marlin/tests/run.sh` fails if the
string appears in the port. Hosts must not depend on the line; the driver,
conformance and the timed replay already ignore it.

---

## 2. `M2024` waits for the running long command

`M2024` only flags the stop and sets the pause state to 6 (deaf); the stop
itself runs from idle handler 23, so it waits for a running dwell, G28, or an
M109/M190 heat-up to reach its target, reading no serial meanwhile.
Live-measured (`firmware/reference/captures/marlin/dwell_timing_2026-12-12.txt`).
`M2025,M2024` stops at once, so that is what the driver sends. Replacement:
stops at once. Details: `marlin/re/notes.md`, "State commands";
`anker-custom-mcodes.md`.

## 3. ADC sample filter seeded with 0

A reading whose 8 samples spread over 100 counts is replaced by the last
accepted reading, which starts at 0. Every boot prints
`bed: maxtemp error: cnt 1, cur 300.00, maxtemp 110`, and a sensor that stays
noisy keeps its last good value forever, hidden from every check.
Replacement: plain averages, as upstream. Details: `marlin/re/notes.md`
(temperature section).

## 4. Frame timeout reported late

A frame timeout is only reported when the next byte arrives. Replacement:
reported when it expires.

## 5. Non-hex checksum read as `0000`

Harmless: the CRC check still fails. Replacement may keep it.

## 6. Cooling line target printed through an int

`=============hotend: err_count: ..., target_temp: %f` is given the target as
an int, so the text is wrong for any non-zero target. Replacement: passes the
number.

## 7. Latched heater fault re-applied only once a second

Between checks a heater could come on. Replacement: also refused at the PWM
level while latched.

## 8. `G36 S` and `G36 T` never finish

### Where it happens

G36 is state command 7 (`0x08059758`). Its step 1 (`0x080597d8`) reads the
parsed letters every time it runs and branches: `L`, `F`, `A` and `B` set the
next step (2 to 5), and no letter sets step 6 (the auto-align). `S`
(`0x08059f2a`: running Z1/Z2 values to 0) and `T` (`0x0805a040`: print
` Z1_value:%3.2f Z2_value:%3.2f`) return without changing the step and
without finishing (`0x0805d038`).

### Why it is a bug

The main loop (`0x08062284`) calls the running command's handler on every
pass, so G36 stays at step 1 for good: `S` clears the values again and
again, `T` prints its line on every pass, `ok` never comes, and the
command never ends. Step 1 reads the shared G-code parser each time. Commands
outside the state table (M2021-M2025, M3003, M290 and others) are parsed and
run between steps. Once one of them has been parsed, G36 finds none of its
letters and takes the no-letter branch: the **auto-align, which runs G28 and
probes the bed**. The GPL version (V3.0.75, `G34_M422.cpp`) is a plain
blocking function, so both letters finished there; the bug came with
V3.1.25's state-machine rewrite.

### How it was established

Read from the binary (`marlin/re/notes.md`, "G36"). Not run on the printer:
the possible auto-align makes `G36 S`/`G36 T` unsafe as "read-only"
queries on stock. **Do not send them to the stock firmware.**

### What the replacement does

`S` and `T` do their one thing and finish (`feature/anker/align_core.cpp`,
host-tested in `marlin/tests/align_test.cpp`).

