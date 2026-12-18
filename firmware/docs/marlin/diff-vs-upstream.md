# Anker's Marlin fork vs. upstream

Rough diff built from strings + observed call sites. We don't have
Anker's Marlin source (the `/home/wz/.platformio/...` dev path strings
confirm it's a private PlatformIO workspace), so this is signatures-
based, not line-based.

## Base version

- `FIRMWARE_NAME:Marlin V8111_V3.2.2 (Oct 12 2024 20:23:05)`
- `SOURCE_CODE_URL:github.com/MarlinFirmware/Marlin`
- `PROTOCOL_VERSION:1.0`
- `EEPROM version V84` — matches **Marlin 2.0.x era**.

Build toolchain: `framework-arduinoststm32` (standard PlatformIO Arduino
core), target `STM32F407VGT6_CCM` (192 KB flash variant with
core-coupled memory).

## Anker additions (relative to upstream Marlin 2.0.x)

- **M3xxx / M2xxx extended command set.** New namespace; see
  `anker-custom-mcodes.md`. ~25 custom M-codes observed.
- **`@` prefix on G-code lines.** Anker introduced a top-level wrapper
  so the Marlin parser can distinguish Anker-framed traffic from
  stray noise. Upstream Marlin uses bare `Nxxx G... *CRC` and starts
  with the N-counter.
- **`+ringbuf:N,328,M`** response line. Not in upstream; reports
  pending-command queue depth. Useful for flow control; our agent
  should respect it.
- **Nozzle-MCU gateway over secondary UART.** A second STM32 lives
  in the hotend module; Marlin acts as its router (OTA + command
  forwarding via `M3011`). Not an upstream feature.
- **Probe routine with averaging + failover.** Strings
  `HOME_Mult_det`, `Mult_det:`, `random_xy_probe`, `Z homing try:%d`
  suggest Anker reworked the auto-level math beyond stock.
- **`Probe: NOZZLE_AS_PROBE` enforcement** with `X must be 0`/`Y must
  be 0` error. Upstream supports nozzle-as-probe as a config flag;
  Anker hard-codes the geometry requirement.
- **Hotend profile table** via `M3035 H<n>`. Multi-hotend hardware
  lookup not in stock Marlin.
- **Custom bootloader (`ANKER_V8111_BOOT_V1.0.3`)** with a two-stage
  boot (`enter boot2` string). Exists for signed updates and nozzle
  MCU flashing.

## What Anker removed or disabled

- No evidence of **input shaping** (`zv`, `ei`, `input_shap*` strings
  absent).
- No evidence of **power-loss recovery** (`power_loss` strings absent).
  Only `RUNOUT` for filament runout.
- No evidence of **Linear Advance K auto-tune**.
- **Display driver code removed** — the LCD is driven by the Linux
  SoC, not the STM32. So Marlin's UI code is excluded from build.

## Author / provenance

- Dev path: `/home/wz/.platformio/packages/...`. The developer is
  "wz" (no attribution in the binary beyond that).
- Comment header seen: `Author: (ANKER, V8111 5X) Last Updated:
  2021-09-03`. Suggests the active codebase dates back ~3 years from
  the build timestamp (Oct 2024), with ongoing maintenance.
- UUID constant: `cede2a2f-41a2-4748-9b12-c55c62f367ff` (probably a
  per-model Marlin-reported printer UUID).

## Our policy towards the fork

*Superseded 2026-12-12 by `replacement-firmware.md`: the goal is a newer
Marlin with the same wire output, and a guide to building it.*

- **Phase 1 (current):** we drive Anker's firmware unchanged. Record
  every observed M-code behavior in this repo.
- **Phase 2 (opt-in, no timeline):** build a minimal Marlin fork
  against upstream + Anker's M3xxx extensions, verify parity, flash
  via the Marlin board's OTA gateway. Benefit: upstream CVE fixes,
  Linear Advance tuning, possible Input Shaping.
- **Phase 3 (future, speculative):** replace Marlin with Klipper.
  Massive win on motion quality but requires reimplementing the
  nozzle-MCU gateway that currently lives in Anker's Marlin.
