# Replacing the Marlin firmware

## The goal

1. **Same output, newer Marlin.** A build on current upstream Marlin that
   behaves on the wire like the firmware on the printer now, so the host
   cannot tell them apart. That host can be our agent or Anker's own app.
2. **It must not hurt the printer.** Every safety feature is kept, the
   hardware limits are unchanged, the bootloader is never touched, and
   there is always a way back to the stock firmware.
3. **The end product is documentation.** The deliverable is a guide: how to
   change upstream Marlin so that it produces what the M5 needs, and how to
   prove it does. A binary is a by-product. Anyone with the guide, the GPL
   source and the captures in this repo should be able to repeat the build.

Flashing is still gated by decision Q2 in `TO-DO.md`: not before v1.00.
Everything up to the flash can be done without risk to the printer.

## How "same output" is measured

The captures in `reference/captures/marlin/` are the reference: the stock
firmware's exact replies to scripted inputs. `tests/fakes/marlin_sim.go`
reproduces them, and `tests/fakes/marlin_sim_replay_test.go` checks that it
does. The same replay becomes the acceptance test for the new firmware:

- **Pass:** every line matches the stock capture, except temperatures and
  the timing of the 3 s report, which are ignored today.
- **Fixed on purpose:** a behaviour listed under "Fix" below may differ,
  but only in the way written there, and the agent's driver must pass its
  tests against both behaviours.
- **Anything else is a failure**, even if it looks like an improvement.

The replay harness has to run against a real serial port, not only the
simulator: the printer running stock (to record and refresh the reference),
and the printer running the new build after a flash we can revert (step d).
There is no bench board.

## The wire contract

What the host depends on, from the live checks of 2026-12-11 (the firmware
the printer runs, v3.1.25). The details are in `anker-custom-mcodes.md`,
section "What a driver must know".

### Keep exactly

| Behaviour | Why the host needs it |
|---|---|
| Frames `@cmd[,cmd...]*CRC16-XMODEM\n` at 1 Mbaud, about 1 KB limit | The framing |
| `ok` then `+ringbuf:q,cap,idle` per frame; blocking commands end `+ringbuf` then `ok` | The driver tells the two apart by order |
| `+ringbuf` counts commands; a running G28 is not counted; capacity is reported, not fixed | Pacing reads the number. Its value may change, its meaning may not |
| Immediate commands skip the queue: M116, M155, M290, M420, M2021–M2025, M3003, M3034 | Stop and status during homing and heating |
| Error lines: `Request retry`, `Crc check failed,<got> != <want>,<frame>`, `Multi pack recv timeout`, `Multi pack too long.`, `waiting`, `Insufficient queue space!` | Resend logic |
| Repeat drop: `ok`, `crc collision...`, `Repeat packet` for a frame equal to the last one | Makes a resend safe. Anker's app may rely on it |
| M114 reports on arrival and again when dequeued; M105 prints `ok T:...` | Status parsing |
| The 3 s ` T:...` report and its `echo: DEBUG:` line | Link-alive detection |
| M420 alone: no `ok` on arrival, then `is_state_cmd:M420 <state> <running>`, its lines, `+ringbuf`, `ok`; it waits for a running long command | The driver matches M420's acknowledgement |
| `echo:current bed leveling state: enabled-<old>, valid-<0/1>, new state-<new>` on every leveling switch (boot, G28, M420) | Leveling-state parsing; valid means every mesh point is within 2 mm |
| M2025's `Warning: Current command <n> is being overridden by command 17.` with the stock command numbers | The number tells the host what the stop interrupted |
| Boot lines, `start`, `hw_ver = 0`, the version line | Reset detection, version check after a flash |
| Power switches: PA7 (stepper driver supply) low at boot, high only on a bare M17, low again on a bare M18/M84 or a stepper-off kill; PC2 (hotend 24 V) high at boot and never switched off | Same electrical behaviour as stock; what PA7 does on the V0.5 board is still unmeasured (`marlin/re/notes.md` "Power switches") |
| The stock temperature checks: thresholds, timing (a reading every 80 ms), their report lines (`echo: hotendtemp count`, `shock start`, `enter prestable/stable state`, the cooling `err_count` lines) and the error report (`TempErrorCode:<n>`, `Error:<msg> , system stopped! Heater_ID:  E0`, then the kill lines); M104/M109 print `Deal M104` / `Deal M109` | Anker's app reports the codes; our agent maps `system stopped!` and `Demage` (`docs/design/errors.md`). Port: `custom-firmware/marlin`, inventory §5 item 1 |
| M2022 pause parks at X10 Y0; M2023 resume; M2024 stop prints `a-STOPDDD!`, clears the queue, heaters off; M2025 same without heaters | Pause and stop |
| M2023 reads no serial until the return sequence has run and the commands kept at the pause are queued again | Commands sent after a resume must not overtake the print |
| The G28 transcript (`marlin/re/notes.md` "G28"): same lines, same order | Anker's app and logs see the same homing; the host ignores it |
| `echo:Home XY First` for pause/resume before homing | State machine |
| Bare `M3003` ends with `echo:M3003 V<n>` | Probe threshold read |
| `Unknown command: "<cmd>"` for unknown codes | Error reporting |
| M112 halts: `Error:Printer halted. kill() called!`, then silence | Standard Marlin. Being dead until power-cycled is the safe failure |
| G28 ends position, `+ringbuf:<n>,cap,1`, `ok` | Homing completion |
| Reboot-to-bootloader command (`xs_uart_send_reboot_backend_device`) handled by the running app | The way into the bootloader for every later flash and rollback |
| Unhomed position after boot `X:-1 Y:248 Z:-0.40` | Matches the stock geometry. A change means the geometry changed |

### Fix (the stock behaviour is a bug; the host copes with either)

Why each one is a bug, where it happens and how it was found:
`stock-bugs.md`.

| Stock behaviour | Fixed behaviour | Note |
|---|---|---|
| `M2024` waits for a running long command (a dwell, G28, an M109/M190 heat-up to its target) and reads no serial meanwhile | Stops at once: ends the wait, halts motion, heaters off | Same lines, earlier. Homing abort on stop is still to do (`marlin/inventory.md` item 4). The driver sends `M2025,M2024`, which stops stock at once too |
| Frame timeout reported only when the next byte arrives | Reported when it expires | The driver handles both |
| Non-hex checksum read as `0000` | Unchanged is acceptable | Harmless, the CRC check still fails |
| ADC filter: a reading whose samples spread over 100 counts is replaced by the last accepted one, which starts at 0. Every boot prints `bed: maxtemp error: cnt 1, cur 300.00, maxtemp 110`; a sensor that stays noisy keeps its last good value forever, hidden from every check | Not ported: readings are plain averages, as upstream | The boot line goes away. The stock checks still need 20 bad readings in a row, so a single noisy reading does not halt |
| The cooling line `=============hotend: err_count: ..., target_temp: %f` is given the target as an int | The target as a number | Same text for target 0, the only target seen in that window |
| A latched heater fault switches the heaters off once a second; between checks a heater could come on | Also refused at the PWM level while latched | Stricter; same lines |
| `pin name is invalid` once per TMC register read: SoftwareSerial calls `stopListening(NULL)`, reads a "pin" from boot1's vector table at address `0x08`, writes GPIOA BSRR with it (possibly driving PA7 or PA15 low, open), then rejects it and prints | No null dereference, no stray GPIO write, no line (STM32duino's SoftwareSerial checks for NULL) | The driver, conformance and replay already ignore the line |
| `G36 S` and `G36 T` never finish: the command stays running, `T` prints on every pass, and a command parsed in between can turn it into the auto-align (G28 and probing) | Each does its one thing and finishes with `ok` | `stock-bugs.md` #8 |

### Decide before porting

| Behaviour | Question |
|---|---|
| Pause is deaf: no serial is read until planned moves finish | Reading serial while still holding the pause is safer (stop works at once). It changes timing that Anker's app may expect |
| M112 needs a power cycle | Keep, unless a Linux GPIO can reset the STM32 (open question in `TO-DO.md`) |

## Must not hurt the printer

- **The stock temperature checks**, read from the V3.1.25 binary
  (`custom-firmware/marlin/re/notes.md`, "Temperature safety layer"), replace
  Marlin's own for the hotend and bed with the same thresholds; the heaters
  are driven by Marlin's software PWM instead of stock's timer PWM (same duty
  cycle, slower switching). A temperature error halts the board like M112.
- **The safety checklist** in `binary-vs-reference-safety.md`, section
  "What our own replacement MUST preserve": thermal protection, MAXTEMP and
  MINTEMP, Anker's damage and shock detectors, no motion before homing, safe
  Z homing, software endstops, watchdog, EEPROM CRC, cold-extrusion guard,
  nozzle-board disconnect detection, frame CRC and size checks.
- **Hardware constants carried over unchanged.** These are the pin map,
  stepper currents, microstepping, StallGuard thresholds, thermal limits and
  PID values, from Anker's GPL configuration, listed in
  `configuration-vs-upstream.md`. Some values are not in the GPL drop and
  must be measured on the printer and matched: `Y_CURRENT_HOME` 1546 mA,
  M4807/M4808, and what changed between the GPL drop (v3.0.75) and the
  running build (v3.1.25).
- **Settings survive the flash.** A newer Marlin has a different EEPROM
  layout, so its first boot resets to defaults: Z offset, mesh, PID, E steps
  and Linear Advance are lost. Back them up with `M503` before flashing and
  restore them after (`docs/ota/our-requirements.md` §3.6). The probe
  threshold (`M3003`) is kept in Marlin's EEPROM and sent to the nozzle
  board at every start-up (`M3003 <n>`, then `M3010`); after a settings
  reset it is 400 until Anker's app sends its saved value (`M3003 V334` on
  this printer, from `gui_config`), which the app does at every start. The
  port does the same. Confirm `M3003` reads the printer's value after a
  flash; we never write it ourselves.
- **The bootloader is never flashed.** The new build goes in through the
  bootloader's own UART update path (`docs/ota/anker-reference.md`, "Marlin
  main firmware"), the same way Anker updates. The bootloader stays Anker's,
  so a bad build can always be replaced.
- **A way back is in hand before the first flash.** The stock image, a
  tested reflash of it, and the backed-up settings.
- **The nozzle-board gateway (M3011) keeps working.** Without it the nozzle
  firmware cannot be updated, and the probe does not work.

## Steps

a. **Reference = the simulator.** The stock behaviour is already captured
   and reproduced in `tests/fakes/marlin_sim*.go`; extend it, don't redo it.
   Added 2026-12-12: the stock `M503` settings dump
   (`tests/fakes/stock/m503.txt`). Live captures are only taken for gaps,
   query-only, with Anker's app paused, as before.
b. **Stock rebuild** is covered by the custom-firmware work: Anker's GPL
   patches applied to their upstream base, `2e9f819d5`
   (`reference/firmware-images/anker-gpl-marlin-patches/`).
c. **Port to current Marlin (the main work).** Take upstream Marlin's
   current release and bring it, one feature at a time, to the state the
   printer needs: the same wire output, the same safety behaviour and the
   full feature set. Each change is defined in the porting guide below:
   what it changes, why, and how to check it did not hurt anything. Work
   lives in `custom-firmware/marlin/`.
d. **No bench board.** Nothing is written to the printer unless it can be
   reverted with the backout plan below, and the plan has been proven first.
e. **Flash** with the backout plan below.

## Backout plan

### Before any write

1. **Keep the stock images.** `boost_firmware.bin` v3.1.25 (the version on
   the printer) and `marlin_firmware.bin` v3.2.2 from Anker's decrypted
   bundle (`$M5_RESEARCH/decrypted-firmware/`), with their MD5s
   checked against `ota_update.in`.
2. **Back up the settings** right before the flash: `M503` (the full dump,
   as in `reference/captures/marlin/m503.txt`), plus `M3003`, `M3034` and
   `M3035` reads. Never write `M3003 V`; the threshold lives on the nozzle
   board and is only compared afterwards.
3. **Prove the backout path first.** The first flash ever done is stock
   v3.1.25 onto a printer already running v3.1.25, through the same route
   Anker uses. It changes nothing, so it is safe, and it shows the
   flash, the version check and the settings comparison all work before
   our build is ever involved.

### Flash and check

4. Flash our build through the bootloader's UART path. The bootloader is
   never written.
5. Within 10 s the version line must appear; then the replay checks
   (query-only) must pass; then the settings are restored from the `M503`
   backup and `M503` is compared line by line; then `M3003` must read the
   same value as before.
6. Motion checks only with the user watching, starting with homing.

### Backing out

Back out on any of: no version line, a replay mismatch, a settings
mismatch, a different `M3003`, any unexpected motion or heating.

7. Stop: `M2025,M2024` in one frame if the board answers (stops at once on either firmware); otherwise power off.
8. Enter the bootloader: `xs_uart_send_reboot_backend_device`, or, if the
   app does not answer, power-cycle and send connect + stay-in-boot in the
   bootloader's listening window before it jumps to the app. The bootloader
   also stays in boot by itself if the app is incomplete (CRC check) and is
   re-entered by the watchdog if the app crashes
   (`docs/ota/brick-vectors.md`).
9. Flash `boost_firmware.bin` v3.1.25, check the version line, restore the
   `M503` backup and compare it, read `M3003`.

### Flashing and fallback (already solved)

- **Image format.** The OTA bundle's encryption is solved: RSA-OAEP-SHA1
  unwrap of `secret_key` with `upgrade.key`, then AES-256-CBC with a zero IV
  (`docs/ota/anker-reference.md` stages 1–2). The signature check is on the
  Linux side, in `upgrade_app`, which is already patched. The bootloader
  does not check the image; it takes whatever the host sends over the UART
  flash protocol (`docs/ota/our-requirements.md` §3.3). The per-session
  `key_data` step uses `marlin.key`, which we hold, and Anker's flasher
  already does it. So our build goes in the same way Anker's does.
- **Image layout.** Anker's `boost_firmware.bin` and `marlin_firmware.bin`
  hold two programs: boot2 (`ANKER_V8111_BOOT_V1.0.3`, runs at
  `0x0800C000`, identical in both files) and the app at `0x08040000`, where
  boot2 jumps. The port's app is linked at `0x08040000`, and
  `custom-firmware/marlin/scripts/package.sh` puts the stock boot2 bytes in
  front of it, so our file has the stock layout and goes through the
  update path exactly as Anker's files do; if that path rewrites boot2, it
  writes the same bytes. (`custom-firmware/marlin/re/notes.md`, "Image
  layout and boot".)
- **Fallback.** `docs/ota/brick-vectors.md`, "Marlin main firmware": the
  second-stage bootloader checks the app's CRC and stays in boot if the app
  is partial. An app that crashes is reset by the watchdog back into boot.
  `xs_uart_send_reboot_backend_device` brings up the bootloader. From
  there, reflash the backed-up stock image or `boost_firmware.bin`. The
  bootloader itself is never written, so this path always remains.
- **Contract item that follows from this:** our build must keep answering
  the reboot-to-bootloader command and keep a watchdog enabled. Those two
  are what make every later reflash possible.

## The porting guide (end product)

Filled in as the steps are done. Each section says what to change, why (the
contract rows it serves) and how it was verified.

1. Base: which upstream Marlin release, and why.
2. Board and pin configuration.
3. Serial framing, CRC, repeat drop and the `+ringbuf` line.
4. Immediate commands and queue gating.
5. Pause, resume and stop (M2021–M2025).
6. Nozzle board gateway, probe threshold, clog detection (M3003, M3011, M3034, M3035).
7. Homing, probing and leveling (Anker's G28 and G29).
8. Safety features and their verification.
9. Build, flash, restore and roll back (the backout plan above).
