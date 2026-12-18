# Marlin Configuration deltas — upstream to M5

Build-time changes required to turn upstream Marlin's `main` branch
into a Marlin that behaves like the M5's. Target version baseline:
**Marlin 2.0.x** (Anker's build uses EEPROM layout V84, which lands
in that release line).

Format:
- **File:** which Marlin header the setting lives in
  (`Configuration.h` or `Configuration_adv.h`)
- **Setting:** canonical Marlin flag or macro
- **Upstream default** → **M5 value**
- **Source:** `[BIN]` = confirmed by firmware strings, `[LIVE]` =
  observed over `/dev/ttyS5` in a probe, `[M503]` = from a direct
  `@M503*7AEA` dump of the running firmware, `[GPL]` = Anker's
  published Marlin source at
  <https://github.com/eufymake/eufyMake-Marlin>, `[INFER]` =
  reasoned from context

## 🟢 GPL source found

Anker published their Marlin fork as
`eufymake/eufyMake-Marlin` (M5 config path:
`release_marlin2.0/maincode/Marlin/Configuration/V8111-5X/ANKER/DVT/`).
This gives us:
- `Configuration.h` (2967 lines)
- `Configuration_adv.h` (4245 lines)
- `src/pins/stm32f4/ANKER-5X/pins_ANKER_V8111_V0_4.h` (300 lines)
- Full `src/feature/anker/` subsystem (align, homing, pause, probe,
  nozzle board, m_cmdbuf, log_debug)

Caveat: the branch is tagged `DVT` (Design Verification Test) —
Anker's pre-production build. The pin map is almost certainly
unchanged from production (same board rev), but some compile-time
defaults in Configuration.h have been overridden in production EEPROM
(e.g. extruder `steps/mm` is 1312 in GPL source, 1371 in our live
M503 — probably a post-DVT recalibration).

Everything in this doc is now sourced. Remaining TBDs (all few) are
called out in §11.

## Pin-map validation (vs. the running binary)

The GPL source gives us pins. To be sure they match our running
`boost_firmware.bin` v3.1.25:

| Check | Expectation | Verified? |
|---|---|---|
| Chip identity | STM32F407VGT6 CCM (100-pin LQFP, PA..PE only) | **YES** `[BIN]` — binary strings: `MARLIN_STM32F407VGT6_CCM CDC in HS Mode` |
| PlatformIO variant | `MARLIN_F4x7Vx` (stock stm32duino, 100-pin F407) | **YES** `[BIN]` — v3.2.2 binary has `framework-arduinoststm32/variants/MARLIN_F4x7Vx/variant.cpp` path string |
| PlatformIO env | `ANKER_MAKE_F4` | **YES** `[GPL]` — `ini/stm32f4.ini` env block |
| Flash app offset | 0x08040000 (256 KB bootloader + 768 KB app) | **YES** `[GPL]` — build offset 0x40000 |
| HSE crystal | 8 MHz | **YES** `[GPL]` — `-DHSE_VALUE=8000000U` |
| NOZZLE_AS_PROBE active | `?X must be 0 (NOZZLE_AS_PROBE)` error string present | **YES** `[BIN]` |
| SENSORLESS_HOMING active | X_STOP=PC14, Y_STOP=PE10 (vs PC15/PE11 mechanical) | **YES** `[LIVE]` — `start-sensorless` / `X-STOPDDD!` during G28 |
| Z_MULTI_ENDSTOPS + USE_Z_SENSORLESS | Z_MIN=PD14 + Z_MAX=PB10 | **YES** `[LIVE]` — `endstop-hitZ1 / endstop-hitZ2` echoes + simultaneous Z1+Z2 stall |
| ANKER_NOZZLE_BOARD | Nozzle MCU reachable via Marlin UART gateway | **YES** `[LIVE]` — `M3011 S1` returns nozzle version |
| ANKER_ANLIGN | dual-Z alignment routine | **YES** `[LIVE]` — `z1_align / z2_align` in G28 trace |
| FLASH_EEPROM_EMULATION | Settings Stored CRC messages | **YES** `[LIVE]` — `Settings Stored (836 bytes; crc 60890)` |

**Z vs. Z2 physical swap — RESOLVED from the GPL source.**
`src/feature/anker/anker_align.cpp` lines 38-41 pin it down:
```c
anker_align.xy[0].x = PROBING_MARGIN;              // Z1 probe → LEFT side
anker_align.xy[0].y = 110;
anker_align.xy[1].x = X_BED_SIZE - PROBING_MARGIN; // Z2 probe → RIGHT side
anker_align.xy[1].y = 110;
```
Then `z1 = probe_at_point(xy[0], …)` / `z2 = probe_at_point(xy[1], …)`.
So **Z1 = LEFT lead screw** (small X), **Z2 = RIGHT lead screw**.
The ACTIVE pins block (`Z_STEP=PC9 / Z_DIR=PB7 / Z_ENABLE=PD3`) drives
the left screw; the commented-out alternative would swap the two.
No live test needed — the source is authoritative.

**One red herring, ruled out.** Anker's bundled framework also ships
a `MARLIN_ANKER_COLOR_3D_V10` variant — that's for a DIFFERENT
product (an STM32H743-based color printer), not our M5. Confirmed by
reading `ldscript.ld` ("NUCLEO-H743II…STM32H743IITx") and
`hal_conf_extra.h` (STM32H7xx HAL). Our M5 uses the stock
`MARLIN_F4x7Vx`.

## 0 — Platform / target

| Setting | Upstream | M5 | Source |
|---|---|---|---|
| `platformio.ini` env | one of many | **`ANKER_MAKE_F4`** (PlatformIO env name in Anker's drop) | `[GPL]` |
| `MOTHERBOARD` | demo board | **`BOARD_ANKER_V8111_V0_4`** | `[GPL]` — `Configuration.h` line 142 |
| Pins file | — | **`src/pins/stm32f4/ANKER-5X/pins_ANKER_V8111_V0_4.h`** | `[GPL]` |
| Bootloader | upstream expects none | Must preserve Anker's two-stage bootloader (`ANKER_V8111_BOOT_V1.0.3`) + `enter boot2` jump. Our Marlin build produces only the main-app region. | `[BIN]` |

### Pin map (from `pins_ANKER_V8111_V0_4.h` in Anker's GPL source)

Full STM32F407VGT6 pin assignments. **Source: `[GPL]`** for every row.

#### Steppers

| Signal | Pin | Signal | Pin | Signal | Pin |
|---|---|---|---|---|---|
| `X_STEP_PIN`   | PE3  | `Y_STEP_PIN`   | PB2  | `Z_STEP_PIN`   | PC9  |
| `X_DIR_PIN`    | PE6  | `Y_DIR_PIN`    | PE8  | `Z_DIR_PIN`    | PB7  |
| `X_ENABLE_PIN` | PE4  | `Y_ENABLE_PIN` | PE7  | `Z_ENABLE_PIN` | PD3  |
| `X_CS_PIN`     | PD1  | `Y_CS_PIN`     | PD0  | — | — |

Second Z stepper (dual-Z screws):

| Signal | Pin |
|---|---|
| `Z2_STEP_PIN`   | PC8 |
| `Z2_DIR_PIN`    | PB5 |
| `Z2_ENABLE_PIN` | PD2 |

Extruder:

| Signal | Pin |
|---|---|
| `E0_STEP_PIN`   | PD15 |
| `E0_DIR_PIN`    | PA15 |
| `E0_ENABLE_PIN` | PA8  |

#### Endstops

| Signal | Pin (with sensorless) | Pin (without sensorless) | Notes |
|---|---|---|---|
| `X_STOP_PIN` | **PC14** | PC15 | sensorless when `SENSORLESS_HOMING` enabled |
| `Y_STOP_PIN` | **PE10** | PE11 | — |
| `Z_MIN_PIN`  | **PD14** | PE1 | Z1 endstop |
| `Z_MAX_PIN`  | **PB10** | PB3 | Z2 endstop (dual-Z) |

#### Probe (nozzle-as-probe path)

| Signal | Pin | State | Notes |
|---|---|---|---|
| `NOZZLE_BOARD_PWR_PIN` | PC5  | HIGH | powers the nozzle coprocessor |
| `PROVE_CONTROL_PIN`    | PC10 | HIGH | probe enable (the one named pin we found in binary strings) |
| `Z_MIN_PROBE_PIN`      | PB0  | HIGH | actual probe-trigger input |

#### Temperature sensors

| Signal | Pin |
|---|---|
| `TEMP_0_PIN`   | PC0 (hotend thermistor) |
| `TEMP_BED_PIN` | PA4 (bed thermistor) |
| `TEMP_BOARD_PIN` | PA0 (commented out in production) |

#### Heaters + heater enable

| Signal | Pin | Notes |
|---|---|---|
| `HEATER_0_PIN`   | PE5 | hotend heater (`INVERTING=true`) |
| `HEATER_BED_PIN` | PB15 | primary bed heater (`INVERTING=true`) |
| `HEATER_BED_CTRL_2_PIN` | PB12 | second bed heater control (`INVERTING=false`) |
| `HEATER_BED_PIN2` | PB4 | legacy, only on board rev 0.2/0.3 |
| `HEATER_EN_PIN`  | PC2 | master heater enable; HIGH to enable |

#### Fans

| Signal | Pin |
|---|---|
| `FAN_PIN`  | PE12 (Fan0 — part-cooling) |
| `FAN1_PIN` | PE13 (Fan1) |
| `FAN2/3`   | commented out (would be PB13/PB14) |

#### Motor + miscellaneous enables

| Signal | Pin | State |
|---|---|---|
| `MOTOR_EN_PIN`                | PA7  | HIGH to enable all motor drivers |
| `DISABLED_MOTION_BEFORE_PIN`  | PC15 | LOW = motion locked until homed |
| `BOARD_VERSION_PIN` / `BOARD_CHIP_PIN` | PA0 / PA1 | hardware revision detect |

#### TMC2209 UART comms (hardware serial, half-duplex)

| Axis | TX/RX pin (single-wire) |
|---|---|
| X  | PC13 |
| Y  | PE9  |
| Z  | PD7  |
| Z2 | PE0  |
| E0 | PC12 |

TMC baud: **19200** (reduced for software-serial reliability). Not
software serial — hardware single-wire UART per axis.

#### TMC SW-SPI (unused unless `TMC_USE_SW_SPI`)

| Signal | Pin |
|---|---|
| MOSI | PD4 |
| MISO | PD5 |
| SCK  | PD6 |

#### Handshake (unused unless `HANDSHAKE` enabled)

| Signal | Pin | Notes |
|---|---|---|
| `HANDSHAKE_SDO` | PC4 | — |
| `HANDSHAKE_SCK` | PB0 | **note: same as `Z_MIN_PROBE_PIN` — mutually exclusive features** |

#### Interface summary

- **4 motion steppers + E** on TMC2209 single-wire UART
- **4 endstop pins** switchable between sensorless + mechanical modes
  via `SENSORLESS_HOMING` flag at build time
- **3 probe pins** for the nozzle-board gateway (power, enable, trigger)
- **Dual bed heater** (PB15 primary + PB12 secondary control)
- **2 fans** on PE12/PE13

## 1 — Serial

| Setting | Upstream | M5 | Source |
|---|---|---|---|
| `SERIAL_PORT` | `0` | **`1`** — USART1 on PA9 (TX) / PA10 (RX). This is `/dev/ttyS5` on the Linux side. | `[GPL]` — Configuration.h line 105 |
| `SERIAL_PORT_2` | n/a | **`3`** — USART3 remapped to PD8 (TX) / PD9 (RX) via `-DPIN_SERIAL3_RX=PD_9 -DPIN_SERIAL3_TX=PD_8` in platformio.ini. This is the nozzle MCU gateway. | `[GPL]` — Configuration.h line 126 + ini/stm32f4.ini env block |
| `SERIAL_PORT_3` | n/a | **`4`** — UART4 (debug port) | `[GPL]` — Configuration.h line 134 |
| `BAUDRATE`   | `250000` | **`1000000`** | `[GPL]` line 118 |
| `BAUDRATE_2` | n/a      | **`1000000`** | `[GPL]` line 127 |
| `BAUDRATE_3` | n/a      | **`115200`**  | `[GPL]` line 135 |
| `BUFSIZE` | `4` | **`512`** (!!!) | `[GPL]` — Configuration_adv.h line 2177. Previously inferred as `8`; GPL source shows a massive queue. |
| `MAX_CMD_SIZE` | `96` | **`64`** | `[GPL]` line 2176 |
| `BLOCK_BUFFER_SIZE` | `16` | **`32`** (with `#else` fallbacks to 16 or 8 for constrained builds) | `[GPL]` lines 2166-2170 |
| `SERIAL_XON_XOFF` | off | off (we use ringbuf feedback instead) | `[INFER]` |
| `ADVANCED_OK` | off | tangential — Anker's `+ringbuf:N,328,M` serves the same role | `[BIN]` |

### Serial: Anker's custom `@...*CRC\n` wrapper

Not a standard Marlin option. Needs a custom patch:

- Replace Marlin's standard checksum (`Nxxx *CS` where CS = XOR-8)
  with the **@-prefix + CRC-16/XMODEM-4-hex suffix** wrapper. See
  `anker-custom-mcodes.md` §CRC.
- Add handling for the 5 UART protocol error responses:
  `Insufficient queue space!`, `crc collision...`, `Request retry`,
  `Multi pack too long.`, `Unknown command: "<cmd>"`. See
  `anker-custom-mcodes.md` §UART protocol error conditions.
- Emit `+ringbuf:N,328,M` after every accepted command (N = queued
  commands, 328 = queue capacity in commands, M = idle flag).

**Alternatively:** ship upstream Marlin's native checksum and make
the `m5-agent` adapt. But then our firmware is incompatible with any
existing Anker Linux-side tool a user might still have.

## 2 — Mechanical / steppers

| Setting | Upstream | M5 | Source |
|---|---|---|---|
| `EXTRUDERS` | `1` | **`1`** | `[LIVE]` — M3035 output `hotend[260, ...]` single hotend |
| `NUM_AXES` | `3` (XYZ) | **`3`** | — |
| `Z_STEPPER_COUNT` | `1` | **`2`** (dual Z screws, Z + Z2) | `[LIVE]` + `[BIN]` — `stepperZ2.stored.stealthChop_enabled`, `endstop-hitZ2`, `z1_align` / `z2_align` |
| `X_DRIVER_TYPE` | A4988 (variant) | **`TMC2209`** | `[BIN]` — StallGuard + StealthChop + per-axis homing current adjustment visible |
| `Y_DRIVER_TYPE` | A4988 | **`TMC2209`** | `[BIN]` same |
| `Z_DRIVER_TYPE` | A4988 | **`TMC2209`** | `[BIN]` same |
| `Z2_DRIVER_TYPE` | undefined | **`TMC2209`** | `[BIN]` — `stepperZ2` symbol |
| `E0_DRIVER_TYPE` | A4988 | **`TMC2209`** | `[BIN]` same family |
| `DEFAULT_AXIS_STEPS_PER_UNIT` | varies | **`{ 128, 128, 400, 1371 }`** (X, Y, Z, E — steps/mm) | `[M503]` — `M92 X128.00 Y128.00 Z400.00 E1371.00` |
| `DEFAULT_MAX_FEEDRATE` | varies | **`{ 250, 250, 50, 60 }`** (mm/s) | `[M503]` — `M203 X250.00 Y250.00 Z50.00 E60.00` |
| `DEFAULT_MAX_ACCELERATION` | varies | **`{ 2500, 2500, 100, 2500 }`** (mm/s²) | `[M503]` — `M201 X2500.00 Y2500.00 Z100.00 E2500.00` |
| `DEFAULT_ACCELERATION` (print) | 3000 | **`2500`** | `[M503]` — `M204 P2500.00` |
| `DEFAULT_RETRACT_ACCELERATION` | 3000 | **`2500`** | `[M503]` — `M204 R2500.00` |
| `DEFAULT_TRAVEL_ACCELERATION` | 3000 | **`2500`** | `[M503]` — `M204 T2500.00` |
| `DEFAULT_MINIMUMFEEDRATE` | 0 | **`0`** | `[M503]` — `M205 S0.00` |
| `DEFAULT_MINTRAVELFEEDRATE` | 0 | **`0`** | `[M503]` — `M205 T0.00` |
| `DEFAULT_MINSEGMENTTIME` | 20000 | **`20000`** µs | `[M503]` — `M205 B20000.00` |
| `JUNCTION_DEVIATION_MM` | 0.013 | **`0`** at runtime (effectively disabled in v3.1.25) | `[M503]` — `M205 J0.00` |
| `DEFAULT_RETRACT_ACCELERATION` | — | **`0.5`** (`R0.5000` — custom Anker field in M205) | `[M503]` — `M205 R0.5000` |
| `X_BED_SIZE` / `Y_BED_SIZE` | 200 / 200 | **`235` / `235`** mm | `[GPL]` — Configuration.h 1391/1392 |
| `X_MIN_POS`, `Y_MIN_POS` | 0 / 0 | likely negative — we see `X:-1.00 Y:248.00` post-home; GPL source has `ANKER_Z_SAFE_HOMING_X_POINT=50, Y_POINT=237` | `[GPL]` + `[LIVE]` |
| `Z_MAX_POS` | 200 | **`250`** mm | `[GPL]` — Configuration.h line 1400 |

### Dual-Z-screw configuration

Needs explicit flags:

```c
#define Z_STEPPER_COUNT 2
#define Z_STEPPER_ALIGN                // G34 support (live-confirmed)
```

`anker_align.eeprom_z1_value` + `z2_value` are persisted dual-Z
offsets, matching Marlin's `Z_STEPPER_AUTO_ALIGN` persistence
behavior.

### StealthChop + StallGuard per axis

```c
#define STEALTHCHOP_XY                 // live-confirmed, all axes
#define STEALTHCHOP_Z
#define STEALTHCHOP_E
#define SENSORLESS_HOMING              // live-confirmed in G28 traces
#define SENSORLESS_PROBING             // probably — Z also uses stall
```

Normal-operation TMC driver currents `[M503]` via `M906`:

```c
#define X_CURRENT  800   // mA
#define Y_CURRENT 1600
#define Z_CURRENT  800
#define Z2_CURRENT 800   // "M906 I1 Z800"
#define E0_CURRENT 1200  // "M906 T0 E1200"
```

Per-axis homing currents (runtime echo
`save_hominng_current=673 887 795 795` → restore `795 887 795 795`):

```c
#define X_CURRENT_HOME 673   // during sensorless homing
#define Y_CURRENT_HOME 887   // (note: Y current goes UP to 1546 mid-cycle — special case)
#define Z_CURRENT_HOME 795
#define Z2_CURRENT_HOME 795
```

StallGuard thresholds `[M503]` via `M914`:

```c
#define X_STALL_SENSITIVITY   80
#define Y_STALL_SENSITIVITY   80
#define Z_STALL_SENSITIVITY  105
#define Z2_STALL_SENSITIVITY 105   // not reported by M503, inferred same as Z
```

Hybrid-threshold (switch between StealthChop/SpreadCycle) `[M503]`
via `M913`:

```c
#define X_HYBRID_THRESHOLD   0     // disabled: always StealthChop on XY
#define Y_HYBRID_THRESHOLD   0
#define Z_HYBRID_THRESHOLD   282   // mm/min — switches to SpreadCycle above this
#define Z2_HYBRID_THRESHOLD  282
#define E0_HYBRID_THRESHOLD  0     // disabled
```

Threshold caveat: the `500 / 520 / 2000` numbers in `start-sensorless=`
echoes are **runtime-applied overrides** during motion, not static
constants. They override the 80/80/105/105 defaults for the homing
pass only.

## 3 — Motion planning — PICK ONE

`[BIN]` — this **changed between versions**. Our agent must choose
which mode to target:

| Mode | Firmware | Notes |
|---|---|---|
| **Junction Deviation** | boost 3.1.25 (running) | `#define JUNCTION_DEVIATION` → takes `J<junc_dev>` only |
| **Classic Jerk** | marlin 3.2.2 (staged) | `#define CLASSIC_JERK` → takes `X<max_x_jerk> Y<...> Z<...> E<max_e_jerk>` |

For our fork, pick Classic Jerk — it matches the v3.2.2 OTA Anker
will eventually push, and it's Marlin's long-time default. Agent-side
motion-tuning UI maps cleanly to per-axis jerk sliders.

```c
#define CLASSIC_JERK
#define DEFAULT_XJERK      // TBD — probably 7-20 mm/s per axis
#define DEFAULT_YJERK
#define DEFAULT_ZJERK
#define DEFAULT_EJERK
#define MINIMUM_PLANNER_SPEED  // TBD
```

Also enabled:

```c
#define S_CURVE_ACCELERATION  // not in binary strings, but modern Marlin default; low risk to enable
#define BABYSTEPPING          // live-confirmed via M290
#define LIN_ADVANCE           // live-confirmed via M900 and "extruder_K_acc"
```

## 4 — Temperature / heaters

| Setting | Upstream | M5 | Source |
|---|---|---|---|
| `TEMP_SENSOR_0` | 1 (100 K EPCOS) | **`5`** — Marlin's #5 = 100K ATC Semitec 104GT-2 (the "shiny red" thermistor common in Anker's build) | `[GPL]` — Configuration.h line 490 |
| `TEMP_SENSOR_BED` | 1 | **`1`** — Marlin standard 100K EPCOS B57540G0104F000 | `[GPL]` line 498 |
| `TEMP_SENSOR_REDUNDANT` | 0 | `0` (not used on M5) | `[GPL]` line 503 |
| `HEATER_0_MAXTEMP` | 275 | **260** (from M3035 hotend profile) | `[LIVE]` + likely matches Configuration.h |
| `HEATER_0_MINTEMP` | 5 | **5** (safe default) | — |
| `BED_MAXTEMP` | 150 | **110** (runtime limit; sensor range extends to 250 per M3033) | `[BIN]` |
| `BED_MINTEMP` | 5 | 5 | — |
| `PIDTEMP` | enabled | **enabled, Classic PID** | `[BIN]` — `Classic PID`, `#define DEFAULT_%sKp %3.2f` |
| `PIDTEMPBED` | enabled | **enabled** | `[BIN]` — bed PID seen via M304 |
| `DEFAULT_Kp/Ki/Kd` (hotend) | per sensor | **P=22.89 I=1.85 D=70.73** for hotend profile 0 | `[M503]` — `M301 P22.89 I1.85 D70.73` |
| `DEFAULT_bedKp/bedKi/bedKd` | per sensor | **P=88.27 I=17.51 D=296.60** | `[M503]` — `M304 P88.27 I17.51 D296.60` |
| `HOTEND_PROFILES` | not stock Marlin | **custom** — M3035 H<n> selects, up to N profiles | `[LIVE]` |
| `THERMAL_PROTECTION_HOTEND` | on | on + Anker extras (`hotend: anker watch error`) | `[BIN]` |
| `THERMAL_PROTECTION_BED` | on | on + Anker `Error:Demage:1 bed / Demage:2 bed` (two-stage detection) | `[BIN]` |

### Fan configuration

Controller fan values `[M503]` via `M710`:

```c
// M710 S255 I0 A1 D60 ; (100% 0%)
#define CONTROLLER_FAN_SPEED       255    // full speed
#define CONTROLLER_FAN_MIN_SPEED     0    // when idle
#define CONTROLLER_FAN_IDLE_TIME    60    // seconds idle before dropping to min
#define CONTROLLER_FAN_AUTO_MODE    1     // Marlin manages it
```

```c
#define E0_AUTO_FAN_PIN       // TBD
#define FAN_SOFT_PWM
#define FANMUXxx              // TBD
#define CONTROLLER_FAN_PIN    // live-confirmed via M710
```

Two feedback-loop fans observed: `Error:Heater Fan feedback`,
`Error:Model Fan feedback`. Requires tachometer inputs — stock Marlin
has `HAS_PWMFANCHECK` but not quite this. Likely a custom Anker addition.

## 5 — Bed leveling + probe

| Setting | Upstream | M5 | Source |
|---|---|---|---|
| `AUTO_BED_LEVELING_BILINEAR` | off | **on** | `[BIN]` — `Bilinear Leveling Grid:`, `BL-Grid-`, `No bilinear grid` |
| `AUTO_BED_LEVELING_UBL` | off | off (bilinear instead) | `[BIN]` absence |
| `RESTORE_LEVELING_AFTER_G28` | off | on | `[M503]` — `M420 S1` persisted + mesh dumped |
| `ENABLE_LEVELING_AFTER_G28` | off | on | `[LIVE]` — `current bed leveling state: enabled-1` after G28 |
| `MESH_INSET` | 0 | **TBD** — need bed geometry to derive | — |
| `GRID_MAX_POINTS_X` / `_Y` | 3 | **`7` × `7`** (49 points) | `[M503]` — mesh dumped as `G29 W I0..I6 J0..J6` |
| `FADE_HEIGHT` (M420 Z) | off | **`1.00` mm** | `[M503]` — `M420 S1 Z1.00` — mesh correction fades out above Z=1 mm |
| `BABYSTEP_ZPROBE_OFFSET` | off | **on** | `[M503]` — `M851 X0 Y0 Z0.16` default current offset |

### Probe: nozzle-as-probe (the critical piece)

```c
#define NOZZLE_AS_PROBE
#define USE_PROBE_FOR_Z_HOMING   // Z homing uses nozzle, not an endstop
#define Z_MIN_PROBE_PIN   (none; stall-based)
#define PROBING_MARGIN   0       // nozzle-as-probe allows X=0, Y=0
```

The firmware enforces `?X must be 0 (NOZZLE_AS_PROBE).` — probe
offset is strictly zero because the nozzle IS the probe.

M3032 lets the user tune the **probe trigger offset distance**
(0.1..0.5 mm) — this corresponds to how much the gantry over-travels
to reliably detect contact. No upstream Marlin flag matches this
exactly; needs a custom `M3032` handler that sets `probe_thres` (a
real variable in Anker's code per the string `probe_thres = %d`).

### Multi-point averaging per probe

Strings `HOME_Mult_det: num:%d`, `Mult_det: num:%d`, `Z homing try:%d
Probe Z at:... diff:...` — Anker probes multiple times per point and
tracks variance. Not an upstream flag; custom addition. Our port
either reimplements this (recommended) or leaves it off and accepts
less accurate first-layer calibration.

## 6 — Endstops / homing

| Setting | Upstream | M5 | Source |
|---|---|---|---|
| `USE_XMIN_PLUG / YMIN_PLUG` | yes | **no** — purely sensorless | `[LIVE]` — G28 traces confirm stall-based |
| `USE_ZMIN_PLUG` | yes | **yes, plus nozzle-as-probe** — Z has real endstops per `endstop-hitZ1`/`endstop-hitZ2` AND nozzle-probe for bed | `[BIN]` + `[LIVE]` |
| `Z_SAFE_HOMING` | off | **probably on** — G28 sequences XY before Z | `[LIVE]` sequence confirms |
| `X_HOME_DIR` / `Y_HOME_DIR` | -1 | **TBD** — need to confirm from the final position after G28 (X:-1, Y:248 suggests X homes min, Y homes max) | `[LIVE]` |
| `QUICK_HOME` | off | TBD | — |
| `HOMING_FEEDRATE_XY` | 50 mm/s | TBD — observable via timing | — |
| `HOMING_FEEDRATE_Z` | 4 mm/s | TBD | — |

### Multi-pass homing

Anker homes each axis TWICE (see G28 phase breakdown). Upstream flag
`HOMING_BACKOFF_POST_MM` + `HOMING_BUMP_MM` + `HOMING_BUMP_DIVISOR`
cover the two-pass behavior; tuning TBD.

## 7 — Advanced

### EEPROM

```c
#define EEPROM_SETTINGS
#define EEPROM_CHITCHAT          // on — "Settings Stored (%d bytes; crc %d)"
#define EEPROM_AUTO_INIT
```

EEPROM backing: STM32 flash emulation. Layout version 84 in Anker's
build. Our fork will use V85+ which is forward-compatible with v84
reads if we ship a migration routine.

### Host keepalive

```c
#define HOST_KEEPALIVE_FEATURE   // confirmed via M113 S%d string
```

### Classic PID banner

```c
#define PID_FUNCTIONAL_RANGE 10
#define PID_PARAMS_PER_HOTEND    // hotend profile support (Anker custom)
```

### Linear Advance

```c
#define LIN_ADVANCE
#define LIN_ADVANCE_K 0          // default; set via M900
```

### Babystepping

```c
#define BABYSTEPPING
#define BABYSTEP_ZPROBE_OFFSET
#define BABYSTEP_INVERT_Z  false
```

### Buffer sizes (from binary debug strings)

```c
#define BLOCK_BUFFER_SIZE      // TBD — printable via the BLOCK_BUFFER_SIZE: %d debug string but not surfaced in M503
#define BUFSIZE                // TBD
#define MAX_CMD_SIZE           // TBD
```

The runtime `+ringbuf:N,328,M` means `BUFSIZE` is 328 commands in v3.1.25 (the
v3.0.75 source has 512).

### Linear Advance

```c
#define LIN_ADVANCE
#define LIN_ADVANCE_K 0.05     // [M503] — M900 K0.05
```

### Babystep

```c
#define BABYSTEPPING
#define DEFAULT_BABYSTEP_Z 0   // [M503] — M290 Z0 (zero at idle)
```

### Endstop offsets (dual-Z align)

```c
// [M503] — M666 Z0.00 (neutral; dual-Z align values persisted
// separately as anker_align.eeprom_z1 / z2)
#define M666_Z_OFFSET 0.00
```

### TMC stepper modes

```c
// [M503] — M569 S1 Z | M569 S1 I1 Z | M569 T0 E
// S1 = StealthChop ON for Z + Z2
// T0 E (no S) → extruder NOT StealthChop (SpreadCycle)
```

## 8 — Features to REMOVE from upstream

The M5 doesn't have these, and Anker stripped them out. For our fork:

| Feature | Why remove |
|---|---|
| LCD / display drivers (`REPRAP_DISCOUNT_SMART_CONTROLLER`, etc.) | Display runs off the Linux SoC via framebuffer; Marlin has no display responsibility |
| SD card (`SDSUPPORT`) | Prints come in over UART from the Linux side |
| `BLTOUCH` and all third-party Z-probe modules | Not present; nozzle-as-probe only |
| `M115` handler | Removed by Anker in v3.1.25 (confirmed — zero hits for FIRMWARE_NAME in the running fw) |
| `MESH_BED_LEVELING` | They use bilinear instead |
| `UBL` | Same |
| Endstop reporting on XY | Uses sensorless |

## 9 — Features to ADD on top of upstream (Anker extensions)

These are NOT in upstream Marlin; we must carry them as patches on
top of a Marlin 2.x fork:

| Addition | Scope |
|---|---|
| `@<cmd>*<CRC16-XMODEM>` wire wrapper | the whole serial parser |
| `+ringbuf:N,328,M` response after every accepted cmd | serial emitter |
| M3003 nozzle probe threshold + fireproof ADCs (V/A0/A1) + nozzle-reset-on-write | new M-code handler + persistence |
| M3011 S<n> — gateway to nozzle MCU UART | serial multiplexer + bootloader pass-through |
| M3030 / M3032 / M3033 / M3034 / M3035 | 5 new handlers (hotend profile, probe offset, bed-level temp, clogged-nozzle detection, calibration) |
| M3004 — nozzle version pass-through | gateway helper |
| Dual-Z sensorless homing with endstop confirmation | hybrid of upstream `SENSORLESS_HOMING` + hit-counter messages |
| Multi-point probe averaging with variance report | custom `probe::multi_sample` routine |
| `z2-stall:%d` + `%c-STOPDDD!` echoes | stall diagnostic layer |
| "Shock error" bed/hotend watchdog (`hotend: shock error: temp_error_count`) | additional thermal protection monitor |
| `set_stepping_mode` / `restore_stepping_mode` echoes around sensorless | TMC runtime mode switcher |
| `set_fan_pwm_num` — multi-fan addressable PWM control | custom fan controller |
| `Error:Demage:1 bed / Demage:2 bed` two-stage thermal damage | custom protection path |
| `Error:Heater Fan feedback / Model Fan feedback` | tachometer feedback loop |
| **M4807 / M4808** — unknown custom codes seen in binary | TBD — M503 dump shows `M4808 S10` emitted as part of report, so this stores an int `S` value |
| M205 field `R` (extra 4-decimal value) | Anker added a field to M205 not present in upstream (seen as `R0.5000`) |

Translation: ~15 patches on top of upstream Marlin. Not trivial, but
all are isolatable code paths; this is tractable with a GPL-compliant
source-level fork + explicit per-feature patches.

## 10 — Features where we deliberately DIFFER

These are Marlin-upstream defaults we WON'T match even though Anker
does:

| Setting | Our stance | Why |
|---|---|---|
| Line-number checksums | drop | We use the `@...*CRC` wrapper; the standard N-prefix checksum is redundant |
| `M115` (firmware info) | **re-enable** in our fork | Anker removed it; we want slicers to introspect |
| M3003 write at every boot | **drop** | V is the probe threshold, already in EEPROM; the boot handshake only reads it |

## 11 — Remaining TBDs

The GPL source + binary cross-check resolved nearly all runtime
behavior. What's left are items that live **only in production
v3.1.25** — Anker added them after the DVT-branch GPL snapshot:

| Item | Status | Notes |
|---|---|---|
| **`M4807 / M4808`** behavior | **Not in GPL source** | Zero hits for `4807` / `4808` as case labels in the DVT branch. Anker added these M-codes between DVT and production. `M503` emits `M4808 S10` and the binary has format strings like `M4808: T = %.2f, O = %.2f` (6 variants: T+O / T+R / T+V / T+W / T+X / T+Y). Looks like a nozzle calibration table: a temperature plus a scalar in one of six axis-letter slots. Full semantics require either: Anker releasing a newer GPL branch, or disassembly of the production binary. |
| **`Y_CURRENT_HOME = 1546`** mid-cycle boost | **Not in GPL source** | Grep of the entire DVT tree for `1546` returns one false positive in a USB VID/PID table. The current-boost logic the runtime shows was added post-DVT. Agent-side impact: our `m5-agent` should MATCH this at runtime (observe + replay the pattern) rather than assume Anker's production uses a constant. |
| **DVT vs. production delta** generally | Observed minor overrides | E steps/mm 1312 → 1371, E max feedrate 300 → 60, LIN_ADVANCE K 0.06 → 0.05. All runtime-tunable; use the M503 values as the source of truth for behavioral parity, GPL values as the compile-time baseline. |

### Everything else is resolved

| Previously open | Now |
|---|---|
| Pin map | ✅ `pins_ANKER_V8111_V0_4.h` complete, mapped by function in §0 |
| MOTHERBOARD / platformio env | ✅ `BOARD_ANKER_V8111_V0_4` / `ANKER_MAKE_F4` |
| Variant + chip | ✅ `MARLIN_F4x7Vx` / `STM32F407VGT6_CCM` |
| SERIAL_PORT / 2 / 3 | ✅ 1 / 3 / 4 (USART1, USART3 remapped PD8/PD9, UART4) |
| Flash app offset | ✅ `0x08040000` (256 KB bootloader) |
| HSE_VALUE | ✅ 8 MHz |
| Steps per unit | ✅ `{128, 128, 400, 1312}` (E = 1371 in EEPROM) |
| Max feedrate | ✅ `{250, 250, 50, 300}` (E = 60 in EEPROM) |
| Max acceleration | ✅ `{2500, 2500, 100, 2500}` |
| Bed size | ✅ 235 × 235 × 250 mm |
| Thermistor | ✅ TEMP_SENSOR_0=5 (100K Semitec 104GT-2), BED=1 (100K EPCOS) |
| Bed leveling | ✅ Bilinear, 7×7 mesh, fade height 1.0 mm |
| BUFSIZE / BLOCK_BUFFER_SIZE / MAX_CMD_SIZE | ✅ 512 / 32 / 64 |
| TMC currents + thresholds | ✅ All resolved via M503 |
| Z1 / Z2 physical orientation | ✅ Z1=left screw (PC9/PB7/PD3), Z2=right (PC8/PB5/PD2) |

## 12 — Where to go from here

1. **Build a `pins_ANKERMAKE_M5.h`** — the pin map is the one big
   remaining blocker. Priority 1.
2. **Build `Configuration.h` + `Configuration_adv.h`** with the
   M503-derived values above; the file is now largely ready to
   compile.
3. **Patch in the Anker extensions** — the ~15 items in §9, as
   self-contained commits.
4. **Test on a sacrificial M5** — never on the only one.
5. **Compile against `MARLIN_F4x7Vx` env**, flash via `xs_uart_*`
   protocol described in `docs/ota/anker-reference.md`.

This is a multi-week effort. It's **not** on the critical path for
our Phase-1 agent — only becomes necessary if we want input shaping,
updated upstream Marlin CVE fixes, or features Anker's fork doesn't
provide. See `docs/features/roadmap.md` Phase 7.

## Appendix — Raw M503 dump

For reference, the full output from `@M503*7AEA` captured on
2026-12-08 against firmware v3.1.25:

```
echo:  G21    ; Units in mm (mm)
echo:; Filament settings: Disabled
echo:  M200 S0 D1.75
echo:; Steps per unit:
echo:  M92 X128.00 Y128.00 Z400.00 E1371.00
echo:; Maximum feedrates (units/s):
echo:  M203 X250.00 Y250.00 Z50.00 E60.00
echo:; Maximum Acceleration (units/s2):
echo:  M201 X2500.00 Y2500.00 Z100.00 E2500.00
echo:; Acceleration (units/s2): P<print_accel> R<retract_accel> T<travel_accel>
echo:  M204 P2500.00 R2500.00 T2500.00
echo:; Advanced: B<min_segment_time_us> S<min_feedrate> T<min_travel_feedrate> J<junc_dev>
echo:  M205 B20000.00 S0.00 T0.00 J0.00 R0.5000
echo:; Auto Bed Leveling:
echo:  M420 S1 Z1.00
   (49 mesh points G29 W I0..I6 J0..J6 — recorded in logs)
echo:; Endstop adjustment:
echo:  M666 Z0.00
echo:; PID settings:
echo:  M301 P22.89 I1.85 D70.73
echo:  M304 P88.27 I17.51 D296.60
echo:; Controller Fan
echo:  M710 S255 I0 A1 D60 ; (100% 0%)
echo:; Z-Probe Offset (mm):
echo:  M851 X0 Y0 Z0.16
echo:; Stepper driver current:
echo:  M906 X800 Y1600 Z800
echo:  M906 I1 Z800
echo:  M906 T0 E1200
echo:; Hybrid Threshold:
echo:  M913 X0 Y0 Z282
echo:  M913 I1 Z282
echo:  M913 T0 E0
echo:; StallGuard threshold:
echo:  M914 X80 Y80 Z105
echo:; Driver stepping mode:
echo:  M569 S1  Z
echo:  M569 S1 I1  Z
echo:  M569 T0 E
echo:; Linear Advance:
echo:  M900 K0.05
echo:; anker anlign:
echo:  z1:0.17
echo:  z2:0.00
echo:; Babystep total:
echo:  M290 Z0
echo:  M4808 S10
```
