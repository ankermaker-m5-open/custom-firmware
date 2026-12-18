# Anker Marlin custom G-code reference

Live-probed on a rooted M5 using `scripts/anker_mcode_probe.py` on
2026-12-08. **Every claim here is annotated with its verification
status** — see `[tags]` in the tables.

**Tags:**
- `[BIN]` — string literal found in the firmware binary
- `[LIVE]` — observed over `/dev/ttyS5` in an actual probe
- `[LIVE-v3.1.25]` — observed on the running firmware specifically
- `[INFER]` — inferred from context, not directly verified

Running firmware: **`boost_firmware.bin` v3.1.25**. A staged update
`marlin_firmware.bin` v3.2.2 ships in the OTA bundle but is not
active yet; several documented behaviors below differ between these
versions, flagged inline as **ΔVERSION**.

Wire framing: **`@<cmd>*<CRC16-XMODEM over payload-bytes>\n`** `[LIVE]`.
Marlin responds with `ok` and `+ringbuf:<queued>,328,<flag>` per
accepted command.

## UART protocol error conditions `[BIN]`

The `@CMD*CRC` wrapper reports these error responses in addition to
`ok`:

| Response | When |
|---|---|
| `Insufficient queue space!` | ring buffer full |
| `waiting`                   | sent with the line above; resend later |
| `Crc check failed,XXXX != YYYY,<frame>` | checksum mismatch; follows `Request retry`. A non-hex checksum reads as `0000` |
| `crc collision...`          | **not** a bad checksum: the same checksum as the previous frame. See "Repeated frames" |
| `Repeat packet`             | the frame was thrown away as a repeat |
| `Multi pack recv timeout`   | a frame took over 200 ms to arrive. Reported only when the next byte arrives |
| `Request retry`             | the printer wants the host to re-send |
| `Multi pack too long.`      | fragmented frame exceeded internal cap |
| `Unknown command: "<code>"` | parser didn't recognize the G/M-code. No `echo:` prefix. Unknown commands are queued and answer when they run (`M3007`, `M5001`: `ok`, `+ringbuf:1,...`, then this line). `M115` is the exception: it is on Anker's priority list but has no handler in V3.1.25, so it answers at once without being queued (`+ringbuf:0,...`) |

Agent must parse these out of the response stream and react (resend
on `Request retry`, back off on `Insufficient queue space!`, log the
rest). All five are single format strings in boost 3.1.25.

### What a driver must know `[GPL]` + `[LIVE]`

- **Several commands per frame** are allowed, separated by commas:
  `@G91,G1 X5,G90*CRC`. Frame limit is about 1 KB.
- **`+ringbuf:<queued>,<capacity>,<idle>`** counts **commands, not bytes**.
  It follows `ok` on every accepted frame. `queued` does **not** include a
  running `G28`. Capacity is 328, but the board
  reported 200 while homing, so use the reported number. `idle` = 1 means fewer
  than 4 moves are planned, **not** that motion has stopped; use `M400` for that.
- **`ok` timing:** normal commands get one `ok` on arrival. Slow ones (`G28`,
  `M109`, …) get it when they finish; `G28` took 43 s.
- **`ok` count is not frame count.** `M105` prints `ok T:...` when it runs,
  on top of the frame's `ok`. Drive flow control from `+ringbuf`, never by
  counting `ok`s.
- **`M420` is immediate but also blocking** (V3.1.25 runs it as a "state
  command"). A frame holding only `M420 S1` gets no `ok` on arrival; the
  board prints `is_state_cmd:M420 3 23`, the leveling lines, then
  `+ringbuf:...` and `ok`. While G28, M109 or another long command runs it
  waits (printing `is_state_cmd:M420 <state> <running command>`), and so do
  immediate commands sent after it. Prefer sending `M420` when idle.
  `[LIVE 2026-12-08 log]` + `[BIN]` (`marlin/re/notes.md` "State commands")
- **Immediate commands skip the queue**, even during homing: `M116 M155 M290
  M420 M3003 M3034` and `M2021`–`M2025`. Their reply comes after `ok` and
  `+ringbuf`. `M2022`/`M2023` before homing reply `echo:Home XY First`.
- **`M114` reports twice**: once on arrival (before `ok`), and again when its
  turn in the queue comes. It counts in `+ringbuf`.
- **A temperature report** (` T:... ` then `echo: DEBUG:...`) arrives every
  3 s. `M155 S0` does not stop it.
- **`G4` dwells end on time** (P500 to P3000, S0, S3, also with 100
  commands queued behind). An earlier reading that 1 s+ dwells hang was
  wrong: its listen windows were shorter than the dwells. Still, **dwell on
  the host** (`M400`, then wait): a stop sent during a `G4` waits for it to
  end. `[LIVE 2026-12-12]`
- **Pause (`M2022`) is deaf**: after its `ok`, the board reads nothing until
  every move already planned has finished (22 s in the test), then parks at
  X10 Y0 and reads what was sent meanwhile, `M2024` included. The 3 s report
  continues. Before homing, `M2022`/`M2023` just reply `echo:Home XY First`.
- **Resume (`M2023`) is deaf too** until its return sequence has run and the
  commands kept at the pause are queued again, so what the host sends next
  runs after them. `[BIN]`
- **Stop (`M2024`)** halts the head mid-move, clears the queue, turns
  heaters off and prints `a-STOPDDD!`, **but only once no long command
  runs**: during a dwell, G28 or an M109/M190 heat-up the board acknowledges
  M2024, reads nothing more, lets the command finish (the dwell its time,
  homing to the end, heating to the target), and only then stops. `M2025`
  replaces the running command at once. So **send `M2025,M2024`** to stop at
  once (the driver's `Stop` does): two `a-STOPDDD!` lines. `[LIVE 2026-12-12]`
  + `[BIN]` `M2025` alone stops without the heater change, printing `Warning: Current command <n> is being overridden by command 17.`
  if something was blocked; `<n>` is the blocked command's number in the
  board's table (2 G4, 4 G28, 12 M109, 13 M190, 15 M400; full table in
  `marlin/re/notes.md` "State commands").
- **Up to 199 commands per frame** were accepted when idle (1006-byte frame).
- **G28** took 27 s on 2026-12-11 (43 s in an older capture). It prints a
  long fixed transcript (currents, StallGuard thresholds, `X-STOPDDD!` per
  pass, probe heights; `marlin/re/notes.md` "G28") and ends with the
  position, then `+ringbuf:<n>,328,1`, then `ok`. Don't parse `X-STOPDDD!`
  as a stop: only `a-STOPDDD!` is one.
- **After boot, unhomed**, `M114` reads `X:-1.00 Y:248.00 Z:-0.40` with
  `Count Z:0`. Bare `M3003` ends with an extra `echo:M3003 V<n>` line.
- **Repeated frames are dropped.** If a frame of 16+ characters has the same
  checksum and first 24 bytes as the one before it, the board answers `ok`,
  `crc collision...`, `Repeat packet` and **does not run it**. So a retry is
  safe, but two identical relative moves in a row lose the second. Send them in
  one frame, or make them differ.
- **`M114` reports where the last planned move ends**, not where the head is now.

`tests/fakes/marlin_sim.go` reproduces all of this. `[LIVE 2026-12-11]`: the
query-only wire check in `reference/captures/marlin/wire_check_2026-12-11.txt`
(script `reference/scripts/analysis/marlin_wire_check.py`) is replayed against
the simulator by `tests/fakes/marlin_sim_replay_test.go`; every line matches
except temperatures.

## Firmware layout on the printer board `[BIN-CONFIRMED]`

Only two STM32s are in scope. There is no "boost coprocessor"; the
"boost" filename in the OTA bundle is **Anker's naming for the
Marlin build itself**. Verified: both binaries share **identical
ARM reset vectors** (`b0510020 e5c20008 85f90008 e5e10008`), same
codebase, different version. Nozzle has a **different** reset vector
(`d0100020 e1500008 ...`) → confirmed as a separate MCU.

```
Main board      STM32F407VGT6 CCM — runs boost_firmware.bin (v3.1.25 on our unit)
  │              OR a newer rev like marlin_firmware.bin (v3.2.2 staged)
  │ /dev/ttyS5 @ 1Mbaud
  │
Linux SoC (Ingenic X2000) — talks to the above
  │
  └── Hotend module (separate STM32)
       Nozzle coprocessor: an old-type (STM8S, text protocol) board running
       firmware 2.0.3. The bundle's nozzle_firmware.bin (v1.0.43) is for the
       new STM32 (GCP) board, not this one.
       Flashed through the main board's secondary UART (gateway
       via M3011).
```

## ΔVERSION — boost 3.1.25 vs. marlin 3.2.2 differences

String-level diff: **936 strings only in 3.1.25**, **1968 only in
3.2.2**. The notable deltas that **change agent behavior**:

| Topic | boost 3.1.25 (running) | marlin 3.2.2 (staged) |
|---|---|---|
| Motion-planning algorithm | `junc_dev` (Junction Deviation) | `max_x_jerk / max_y_jerk / max_z_jerk / max_e_jerk` (Classic Jerk) |
| M115 FIRMWARE_NAME banner | **absent** (`FIRMWARE_NAME:` has 0 hits in binary) | present (full banner string) |
| Stall-detection echo | `%c-STOPDDD!` (per-axis letter) | **no equivalent found** — refactored or removed |
| Bed-leveling state echo | `echo:current bed leveling state: enabled-N, valid-N, new state-N` | absent |
| Multi-point probe echo | `echo_<N-X> = Mult_det / HOME_Mult_det ...` | absent |
| Build toolchain fingerprints | sparse | `/home/wz/.platformio/...` paths included |

**Agent implication:** an OTA from 3.1.25 → 3.2.2 would change the
echo stream the agent parses AND the motion-config schema the agent
writes. Either pin to one version (preferred: v3.1.25 since it's
stock), or feature-flag the parser.

## CRC

`CRC-16/XMODEM` over the payload bytes only.

```python
def anker_crc(payload: str) -> int:
    crc = 0
    for b in payload.encode("ascii"):
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if (crc & 0x8000) else (crc << 1)
            crc &= 0xFFFF
    return crc
```

Verified against 15 captured log pairs. See `scripts/anker_crc_detect.py`
for the derivation.

## Boot handshake (observed verbatim)

```
=> @M3003 V334*3DA8      set nozzle probe threshold (writes EEPROM + resets nozzle)
=> @M114*E5FC            read position
=> @M3011 S1*098D        nozzle SW version
=> @M290 Z0.000*9BBF     zero babystep
=> @M3035 H0*4857        pick hotend profile
=> @M155 S3*39C5         auto-report temps every 3 s
=> @M221*B95A            flow %
=> @M420 S1*8117         enable mesh bed leveling
=> @M114*E5FC            re-read position
=> @M116*C5BE            wait temp
```

**Correction 2026-12-11 — `M3003 V` is not a SKU.** Anker's GPL source
(`added-files.patch`, `GcodeSuite::M3003`) comments it as "set nozzle board
threshold": `V` is the strain-gauge probe trigger threshold (compile-time
default 400), `A0`/`A1` are the fireproof ADC values. The live echo format is
identical. **Confirmed on production firmware:** Anker's app calls the value
`nozzle_threshold` and keeps it as `NOZZLE_THRESHOLD` in
`/usr/config/param_dir/gui_config`. It re-sends it at every app start.

Agent rules:
- **Read with bare `M3003`. Never write `V` unless restoring a value read from
  the same printer.** A wrong threshold changes how hard the nozzle presses
  into the bed before the probe triggers.
- 334 is this printer's value. Never ship it as a constant. When replacing
  Anker's app, carry over `NOZZLE_THRESHOLD` from that printer's `gui_config`.
- Every `V` write also stores EEPROM and power-resets the nozzle.

## The M3xxx range

**Live** is from the probe; "write" / "read" indicates mutation
potential.

| Code | Form | Live behavior (v3.1.25) | Role / Purpose |
|---|---|---|---|
| **M3001** | bare | silent | Unused slot. Strings exist; parser doesn't wire. |
| **M3001 V\<n\>** | setter | — | Not safely probed; family-level setter. |
| **M3002** | bare | silent | Unused. |
| **M3003** | bare READ | `echo:M3003 V 334` + `echo:M3003 A0 0` + `echo:M3003 A1 0` + `echo:M3003 V334` | **Nozzle probe threshold (V) + fireproof ADC values (A0 / A1)** `[GPL]`. |
| **M3003 V\<n\>** | WRITE | `Settings Stored` + nozzle power-reset | **Writes the probe threshold to EEPROM; forces nozzle re-init.** Destructive. |
| **M3004** | bare READ | `echo:M3004 2.0.3` | **Nozzle board software version** (another way to read it, no reset needed). |
| **M3005** | bare READ | `echo:M3005,0` | Integer getter; returns 0 on an idle printer. Semantics TBD (counter? state?). |
| **M3006** | bare | `Unknown command: "M3006"` | **Dead code point** — reserved string, no handler. |
| **M3007** | bare | `Unknown command: "M3007"` | Dead. |
| **M3008** | bare | `Unknown command: "M3008"` | Dead. |
| **M3010** | bare | `Unknown command: "M3010"` | Dead. |
| **M3011 S0** | query | `ANKER_V8111_BOOT_V1.0.3` | **Marlin bootloader version (local to this STM32).** |
| **M3011 S1** | query | `[nozzle-558]:software_version: 2.0.3` after nozzle-up, else `ANKER_V8111_HW_V0.0.0_SW_V0.0.0` stub | **Nozzle MCU gateway** — forwards an SW-version query to the hotend. |
| **M3011 S\<other\>** | query | silent | S2/S10/S255 all accepted but return nothing. |
| **M3013 W\<str\>** / `R\<n\>` | WRITE / READ | — | String R/W (persistent kv). Not probed as setter. |
| **M3015 S\<str\>** | WRITE | — | String set. |
| **M3016 P\<n\> S\<n\>** | WRITE | — | PID or heater channel config. |
| **M3020** | bare | silent | Setter family; needs V. |
| **M3020 V\<n\>** | WRITE | — | Writes a value; not probed. |
| **M3030 C\<n\>** | WRITE | — | Calibration set. Not probed. |
| **M3030 T\<n\> P\<n\>** | WRITE | — | Calibration set (table/point). |
| **M3032** | bare | silent | Needs `P<0.1-0.5>` — **nozzle-as-probe trigger offset.** |
| **M3033** | bare | silent | Needs `S<60-250>` — **bed-leveling target temperature.** |
| **M3034** | bare | silent | **Clogged-nozzle detection** `[GPL]`, not filament runout. Setters: `[C<cancel-alarm>] [S<switch>] [T<threshold>]`. Filament runout is sensed on the Linux side (`material_detect.ko`). |
| **M3035** | bare READ | `echo: M3035 [H<hotend type>] = 0, hotend[260, 22.89, 1.85, 70.73]` | **Hotend profile.** Fields: type, max_temp, PID P, PID I, PID D. |
| **M3035 H\<n\>** | WRITE | — | Select hotend profile. |

## M2021–M2025 — print flow control

**Corrected 2026-12-11.** Earlier versions called these per-axis sensorless
homing. The probes that suggested it were sent while a `G28` was still running,
so its output was credited to the wrong commands. Anker's source and the stock
Linux app (`printer_send_suspend_cmd` and friends) agree on the real meaning:

| Code | Anker's name | What it does |
|---|---|---|
| **M2021** | query freebuf | replies `+ringbuf`, then `ok`; works even when the queue is full |
| **M2022** | suspend | finishes planned moves, sets the queue aside, parks at X10 Y0. Heaters stay on |
| **M2023** | resume | returns to the saved position and restores the queue |
| **M2024** | stop | clears the queue, stops motion at once, **turns heaters and fans off** |
| **M2025** | clear | clears the queue and stops motion at once; heaters unchanged |

Each replies a plain `ok` immediately, before the action has finished. The agent
should use these for pause, resume and abort. After a sudden stop, re-home before
trusting the position.

`M2030` / `M2031` need an `order` parameter and are not understood. Homing is
done by `G28` alone.

## G28 — the full homing cycle (live-captured)

A single `@G28*4C91` on this firmware runs this 4-phase routine:

```
Phase 1 — X sensorless (2 passes for accuracy)
  save_hominng_current=673 887 795 795
  set_stepping_mode=1 1 1 1
  start-sensorless=500 0 0 0         (X threshold 500)
  X-STOPDDD!                          (pass 1)
  start-sensorless=500 0 0 0
  X-STOPDDD!                          (pass 2)
  axis: 0 pos: -9.992188  threshold: -15.000000
  restore_stepping_mode=0 1 1 1
  restore_hominng_current=795 887 795 795

Phase 2 — Y sensorless (2 passes)
  start-sensorless=0 520 0 0         (Y threshold 520)
  Y-STOPDDD!
  start-sensorless=0 520 0 0
  Y-STOPDDD!
  axis: 1 pos: 10.000000  threshold: 15.000000
  restore_stepping_mode=0 0 1 1
  restore_hominng_current=795 1546 795 795

Phase 3 — Z1 + Z2 sensorless simultaneously (2 passes)
  start-sensorless=0 0 2000 2000     (Z thresholds 2000 each)
  endstop-hitZ2=8 2
  Z-STOPDDD! + trigger!!
  endstop-hitZ1=12 0
  (pass 2)
  endstop-hitZ1=4 1
  Z-STOPDDD! + trigger!!
  endstop-hitZ2=12 0
  at_home= -6.0025 -0.1600 0.1600 0.0000
  z1_align=0.17 0.17
  z2_align=0.00 0.00                 ← **dual-Z misalignment measured in mm**

Phase 4 — nozzle-as-probe bed touch (2 passes)
  probe_start
  Z-STOPDDD! + probe trigger!!
  echo: Z homing first=-3.92
  probe_start
  Z-STOPDDD! + probe trigger!!
  echo_<2-0> = Z homing try:0 Probe Z at:-3.93 diff:0.01 -3.93 2157
  at_home= -3.9350 -0.1600 0.1600 0.0000
  current bed leveling state: enabled-0, valid-1, new state-1

Final park: X:117.00 Y:117.00 Z:2.00
```

**Key takeaways for the agent:**

- `z2_align` reports dual-Z-screw misalignment (ours is 0.00 → perfectly
  level; `z1_align=0.17` means Z1 motor is 0.17 mm off the ideal plane).
- `Probe Z at:-3.93 diff:0.01` is the probe repeatability — 0.01 mm
  between the two probe tries. Marlin logs this as the leveling
  accuracy metric.
- The bed-leveling state machine has three variables: **enabled**,
  **valid**, **new state**. On completion: `enabled-0, valid-1,
  new state-1`.
- Parsing cue: Marlin emits `trigger!!` on each successful stall /
  probe hit — a reliable marker for "home/probe succeeded".
- **TMC currents are scaled during homing** (`save/restore_hominng_current`).
  Normal operating current is restored afterward. Agent-side timing
  logic must account for this if monitoring stall events live.

Related context in `boost_firmware.bin` v3.1.25:
`echo:anker_align stop!`, `echo:z1:%3.2f z2:%3.2f`,
`anker_align.eeprom_z1_value`, `endstop-hitZ1/Z2`.

Full captured trace: `reference/captures/marlin/probe_z_final.txt` (from the probe
session, ~690 lines).

## Related standard Marlin motion behavior

- **M112** emergency stop: `ok`, `+ringbuf`, `echo:M112 Shutdown`,
  `Error:Printer halted. kill() called!`, then **total silence** (not even
  the 3 s report) until the printer is power-cycled. `[LIVE 2026-12-11]`.
  An older note said it reboots in ~2 s; that was not reproduced.
- **`pin name is invalid` echo spam** during motion-related commands
  comes from a null-pointer bug in stock's SoftwareSerial, once per TMC
  register read: it takes a "pin" from address `0x08` (boot1's vector table),
  rejects it and prints this line, after a GPIO write that may drive PA7 or
  PA15 low (stock bug #1 in `stock-bugs.md`). The replacement
  firmware does not have the bug and does not print it; hosts must not
  depend on it.

## The M5xxx range

| Code | Form | Live behavior | Role / Purpose |
|---|---|---|---|
| **M5001** | bare | `Unknown command: "M5001"` | **Rejected without params.** Firmware format hint: `<Pnnn> A<nnn>`. Safe to probe only with specific values once we know what P/A mean. |
| **M5130** | bare | `Unknown command` | Dead. |

## Standard M/G-codes Anker uses

Caveat `[BIN]`: Anker's Marlin is heavily stripped. **`M115` is
removed entirely from the running firmware (boost 3.1.25).** Not
just the handler — the FIRMWARE_NAME / MACHINE_TYPE / EXTRUDER_COUNT
/ PROTOCOL_VERSION banner strings are ALL absent from the binary.
The staged v3.2.2 brings the banner strings back; whether the handler
is also back we won't know until an OTA lands.

### Motion / feedrate
- `G0 G1 G2 G3 G4 G21 G28 G29 G34 G36 G92`
- `M114` — report position (`X:… Y:… Z:… E:… Count X:… Y:… Z:…`)
- `M201 M203 M204 M205` — accel / feedrate / jerk limits

### Temperature
- `M104 M109` — set / wait hotend
- `M140 M190` — set / wait bed
- `M105` — poll (`ok T:… /… B:… /… @:… B@:…`)
- `M155 S<s>` — auto-report cadence (0 to silence)
- `M301 M304` — PID
- `M116` — wait for temp

### Fan / aux
- `M106 M107 M209 M221 M290`

### Leveling / probe
- `M48 M420 M421 M851 M666`

### Stepper driver (TMC)
- `M569 M906 M913 M914`

### Advanced
- `M710 M900 M999 M112`

### Safety / status
- `M112` — emergency stop
- `M115` — **REJECTED by Anker**

## Multi-stepper detail (what the live firmware supports)

From boost v3.1.25 strings, the running firmware wires **four
steppers**: X, Y, Z, Z2 (dual Z screws), plus E. Confirmed:

- `stepperX.stored.stealthChop_enabled set success`
- `stepperY.stored.stealthChop_enabled set success`
- `stepperZ.stored.stealthChop_enabled set success`
- `stepperZ2.stored.stealthChop_enabled set success`

And it has the `homing - E_HOME_X/Y/Z/I_ERROR` error strings — the
"I" slot is unused on this hardware but reserved. No dual-X / dual-Y.

## Nozzle MCU (separate STM32)

Confirmed via M3003 V-triggered nozzle reset:
- Device prefix: `[nozzle-558]`
- Current SW: `software_version: 2.0.3`
- The bundle's `upgrade_tmp/nozzle/v1.0.43/nozzle_firmware.bin` (38 KB,
  Cortex-M) is the new-type (GCP) board's firmware; this printer's board is
  the old type (text protocol, 2.0.3). `558` is a source line number in
  Anker's build, not an ID (`custom-firmware/marlin/re/notes.md`).


M3011 is the sole gateway from main Marlin to nozzle MCU; everything
else about the nozzle module (heater control, filament sense) is
done over Marlin's own hotend pins.

## Still open (safe-to-probe pass remaining)

- `M3020 V<n>` — setter family; destructive-risk, skipped.
- `M3030 C<n>` vs `M3030 T<n> P<n>` — both are setters.
- `M5001 P<n> A<n>` — setter form with meaningful params.
- `M3004` on a stock firmware version — our printer returned the
  nozzle version; does v3.2.2 return something different?
