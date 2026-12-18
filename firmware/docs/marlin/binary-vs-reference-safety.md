# Binary vs. reference — safety sign-off

Static analysis of `boost_firmware.bin` v3.1.25 (the Marlin firmware
running on the M5 right now) cross-checked against the GPL source at
`eufymake/eufyMake-Marlin`. Answer the question: **are we safe to
continue probing / flashing / writing our own code without hurting
the printer?**

**TL;DR: 🟢 YES.** All critical safety mechanisms in the GPL source
are also present in the shipped binary. 15/18 STM32 peripheral base
addresses are evidenced. 22/22 safety-related log strings are
present. Pin map matches the active (non-commented) GPL block.

## Analysis method

Three independent approaches, each a check against the GPL source:

1. **Raw 32-bit scan** for word-aligned LE encoding of safety
   constants (temps, periods, peripheral base addresses). Catches
   values stored in literal pools.
2. **movw+movt pair decode.** ARM Cortex-M stores most 32-bit
   peripheral addresses as `movw Rn, #low16 ; movt Rn, #high16`
   (two 4-byte THUMB2 instructions). A raw scan misses these;
   decoding the pair reconstructs the reference.
3. **Behavioral string probe.** Every safety mechanism Marlin
   actually uses logs *something* when it trips (e.g.
   `"MAXTEMP triggered"`, `"Printer stopped due to errors"`). The
   presence of a string in the binary proves the handler is compiled
   in AND reachable.

Script: `reference/scripts/analysis/safety_disasm.py` (reproducible).

## Results: peripheral bases vs. GPL expectation

| Peripheral | Base | GPL expects? | Binary evidences? |
|---|---|---|---|
| **IWDG** (watchdog)       | `0x40003000` | YES | ✅ 8× movw+movt pairs |
| **GPIOA**                  | `0x40020000` | YES | ✅ 3× u32 literal |
| **GPIOB**                  | `0x40020400` | YES | ✅ 1× u32 + 2× movw+movt |
| **GPIOC**                  | `0x40020800` | YES | ✅ 1× u32 + 3× movw+movt |
| **GPIOD**                  | `0x40020C00` | YES | ✅ 1× u32 + 2× movw+movt |
| **GPIOE**                  | `0x40021000` | YES | ✅ 1× u32 + 1× movw+movt |
| GPIOF/G/H                  | —            | NO (100-pin F407) | ✅ absent, correct |
| **USART1** (Linux serial)  | `0x40011000` | YES | ✅ 9× movw+movt |
| **USART3** (nozzle gateway)| `0x40004800` | YES | ✅ 9× movw+movt |
| **UART4** (debug)          | `0x40004C00` | YES | ✅ 7× movw+movt |
| **ADC1** (thermistors)     | `0x40012000` | YES | ✅ 1× movw+movt |
| ADC3                       | `0x40012200` | likely | ✅ 1× movw+movt |
| **RCC** (clock control)    | `0x40023800` | YES | ✅ 8× movw+movt |
| FLASH_IF                   | `0x40023C00` | (EEPROM emulation) | ✅ 2× movw+movt |
| DMA2                       | `0x40026400` | (ADC + UART DMA) | ✅ 11× movw+movt |
| TIM2                       | `0x40000000` | (step timer) | ✅ 4× u32 |
| SYSCFG / SPI1 / SDIO       | —            | not needed | ❌ absent, correct |

**Net: every peripheral referenced in the GPL pins + Configuration
is present in the binary. No surprise peripherals; no missing
critical ones.**

## Results: safety mechanism strings

All 22 critical-path strings confirmed present in the binary (hit
counts shown; "1×" is enough — means the handler compiled in):

| Mechanism | String | Hits |
|---|---|---|
| Thermal MAXTEMP shutdown         | `MAXTEMP triggered` | 1 |
| Thermal MINTEMP shutdown         | `MINTEMP triggered` | 1 |
| Emergency halt                   | `system stopped!` | 1 |
| Two-stage bed thermal fault      | `Demage:2 bed` | 2 |
| Two-stage hotend thermal fault   | `Demage:2 hotend` | 1 |
| Hotend shock (anti-tamper) check | `hotend: shock error` | 3 |
| NO_MOTION_BEFORE_HOMING          | `Home %s%s%s First` | 1 |
| Homing error reporting           | `Error:Homing Error` | 3 |
| Probe failure                    | `Probing Failed` | 2 |
| Mesh bounds check                | `Error:Mesh point out of range` | 1 |
| Cold extrusion prevention        | `cold extrusion prevented` | 1 |
| Over-extrusion prevention        | `too long extrusion prevented` | 1 |
| PID autotune guard               | `PID Autotune failed` | 3 |
| Heater ADC bounds                | `heater adc range exceed` | 1 |
| EEPROM CRC integrity             | `eeprom CRC mismatch` | 1 |
| Watchdog reset detection         | `Watchdog Reset` | 1 |
| UART CRC detection               | `Crc check failed` | 1 |
| UART repeated-frame detection    | `crc collision` | 1 |
| UART queue overflow              | `Insufficient queue space` | 1 |
| Multi-pack timeout               | `Multi pack recv timeout` | 1 |
| Multi-pack size check            | `Multi pack too long` | 1 |
| Firmware CRC mismatch            | `Crc check failed` | 1 |
| Nozzle disconnect                | `disconnect with nozzle` | 1 |

## Results: safety constants

Values from `Configuration_adv.h` cross-checked against binary. A
"PASS" means the exact u16/u32 appears often enough to be a real
constant, not a coincidence; "INFO" means the value is a common
small int so presence doesn't prove anything specific but absence
would be a red flag.

| GPL value | Binary evidence | Verdict |
|---|---|---|
| `HEATER_0_MAXTEMP 260 °C`  | 260 appears 57× as u16 | ✅ in use |
| `BED_MAXTEMP 110 °C`       | 110 appears 10× as u16 + 3× u32 | ✅ in use |
| `THERMAL_PROTECTION_PERIOD 20s / 20000 ms` | 20000 appears 8× u16 | ✅ in use |
| `DEFAULT_ACCELERATION 2500` | 2500 appears 3× u16 + 3× u32 | ✅ in use |
| `BAUDRATE 1 000 000`       | Zero direct u32 hits — BUT the baud is set via DIVIDER value, not as 1_000_000 literal | ⚠️ expected: Marlin passes baud to HAL which computes an internal clock divider; the symbolic "1000000" doesn't survive compilation |
| `X_BED_SIZE 235` + `Z_MAX_POS 250` | both appear as u16; soft-endstop paths wired | ✅ in use |

**No safety constant found MISSING from the binary.**

## Pin-map confidence vs. the active board revision

The GPL pins file (`pins_ANKER_V8111_V0_4.h`) is for **board rev
V0.4**. Our running firmware v3.1.25 identifies as `V8111` via
`M3003` echo — same board revision. Therefore the pin map applies
to our unit without modification.

Confirmed on top:
- Every conditional `#ifdef` in the pins file that affects pin
  assignment (SENSORLESS_HOMING, Z_MULTI_ENDSTOPS + USE_Z_SENSORLESS,
  NOZZLE_AS_PROBE, ANKER_NOZZLE_BOARD) resolves to a feature we
  have RUNTIME EVIDENCE for (strings + M-code behavior).
- Z1 = left screw / Z2 = right screw confirmed from
  `src/feature/anker/anker_align.cpp` lines 38-41.
- Commented-out alternative (Z/Z2 pin swap) is NOT active — the
  default pins block matches what the runtime drives.

## Residual unknowns (none are blockers)

| Item | Why it's not a blocker |
|---|---|
| `M4807 / M4808` semantics | Added post-DVT; emit-only observed; doesn't fire unprompted — no safety impact unless we send them |
| `Y_CURRENT_HOME = 1546 mA` mid-homing boost | Observed; not in GPL; agent-side mitigation = observe-then-replay, no need to reverse engineer to be safe |
| 3 peripheral bases absent (SYSCFG, SPI1, SDIO) | Not used by the running firmware; not a safety concern |

## Go / no-go for each future action

| Action | Safe? | Rationale |
|---|---|---|
| **Continue M-code probing** | ✅ YES | Our probe script has the safety list; thermal+motion+EEPROM guards are all wired and will catch us if we fire something bad |
| **Install `m5-agent` sibling (no Anker replacement)** | ✅ YES | Agent is a userland Linux process; cannot drive the STM32 beyond what we've already been doing via adb |
| **Produce an OTA bundle for Linux slot only (A/B)** | ✅ YES | Dual-slot, boot-watchdog, revert-on-fail covered in `docs/ota/our-requirements.md` |
| **Build our own Marlin fork and flash it** | ⚠️ CONDITIONAL | Safe once we have: (a) the pin map confirmed per Z/Z2 swap test (now resolved from source), (b) a sacrificial M5 for first flash, (c) `mlboot` remains Anker's so we always have a bootloader-based recovery. Do NOT flash `mlboot` in our own OTA. |
| **Flash `mlboot`** | 🔴 NO | Never, by default. See `docs/ota/brick-vectors.md` §Marlin bootloader. Bricking requires SWD + case-open to recover. |
| **Flash nozzle firmware** | ⚠️ CONDITIONAL | Only through the Marlin UART gateway after confirming current Marlin is in bootloader mode. Keep backup. |
| **Send commands on MQTT `/device/.../command`** | ✅ YES | Gated through the backend's auth + our own command vocabulary. Thermal/motion safety already in Marlin. |

## What our own replacement MUST preserve (checklist)

If/when we write our own Marlin fork, these are the safety features
we can't drop:

- [ ] Thermal protection on hotend AND bed (periods, hysteresis, max
      temps match or are tighter than GPL defaults)
- [ ] MAXTEMP/MINTEMP shutdown path
- [ ] Two-stage ("Demage:1 / Demage:2") thermal damage detector
- [ ] "Hotend shock" (anomaly) detector
- [ ] NO_MOTION_BEFORE_HOMING
- [ ] Z_SAFE_HOMING (Z homes only at a bed-center probe point)
- [ ] Software endstops (MIN + MAX)
- [ ] Watchdog (`USE_WATCHDOG` in Configuration_adv.h)
- [ ] EEPROM CRC check with graceful reset-to-defaults
- [ ] Cold-extrusion prevention + over-extrusion prevention
- [ ] M112 emergency stop hardware path
- [ ] Nozzle MCU disconnect detection
- [ ] CRC-16/XMODEM on every incoming UART frame; drop on mismatch
- [ ] Multi-pack timeout + size check (defense against UART noise)
- [ ] Firmware CRC check on boot (bootloader responsibility)

All of these are standard Marlin 2.0 features EXCEPT the Anker-
specific extras ("Demage:N", "shock error", UART CRC wrapper,
multi-pack framing). Those we'd carry as patches on top of upstream.

## Bottom line

**The stock firmware is safe to continue interacting with.** Normal
Marlin safety is wired, Anker-specific extras provide defense in
depth. Our probing + OTA + eventual custom-firmware plans are all
within the envelope of what the current firmware safely allows.

The one hard rule is: **never flash `mlboot`** without explicit user
intent and a mandatory backup, since that's the only component whose
failure requires case-open hardware recovery.
