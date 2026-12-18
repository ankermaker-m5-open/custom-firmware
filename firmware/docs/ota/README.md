# OTA safety reference

Everything our replacement OTA needs to know to not brick the printer
or any of its MCUs. Built by reverse-engineering Anker's existing
pipeline binaries (`upgrade_app`, `upgrade_cmd`) and OTA package
contents.

**Read in order:**

1. **`anker-reference.md`** — how Anker's OTA actually works, step
   by step. The source of truth for behavior we might reproduce or
   deliberately deviate from.
2. **`brick-vectors.md`** — every place a mistake kills a component,
   with recovery routes.
3. **`our-requirements.md`** — safety invariants our `m5-agent` OTA
   MUST meet, mapped to Anker's choices.

## The short version

The M5 is a **multi-MCU** printer. A naïve OTA that only thinks about
"Linux" will brick at least one of the following on a bad update:

- **Linux SoC** (Ingenic X2000) — mitigated by dual-slot A/B
- **Marlin motion board** (STM32F407VGT6)
  - *main firmware* — recoverable via the Marlin bootloader
  - *bootloader itself* (`mlboot` / `mlboot_v2`) — **flashing this is
    the ultimate brick risk; no SWD without opening the case**
- **Nozzle board** (small STM32 in the hot-end)
  - *main firmware* — recoverable through the Marlin UART gateway
  - *bootloader* — not touched by Anker's OTA; brick risk unclear
- **Future / optional MCUs** present in `upgrade_app` strings but not
  on our M5 unit: **boost** (backup Marlin), **button**, **mtbox**
  (material box / AMS?), **calibr** (calibration-data payload)

Each MCU has its own flashing route, its own bootloader state, its
own recovery mechanism. Our replacement must handle them individually
AND understand that **not every M5 variant has the same set**.

## Non-obvious findings worth knowing up front

1. **Anker's OTA is driven by shell scripts + flag files**, not a
   monolithic binary. `/usr/data/upgrade/upgrade_<component>` flag
   files trigger per-component flash threads. We can reuse this
   pattern or replace it wholesale.

2. **The Marlin board's flash protocol is `xs_uart_* / GCP_CMD_*`** —
   a 6-command bootloader protocol over `/dev/ttyS5`. See
   `anker-reference.md` §4. This is what we have to speak to update
   Marlin without rewiring. No STM32 built-in bootloader involvement.

3. **The nozzle MCU is flashed THROUGH the Marlin board** — Marlin
   acts as a UART relay. We cannot flash the nozzle while Marlin is
   in its main application; Marlin itself has to be in bootloader
   mode to run the gateway.

4. **Anker's "boost" IS NOT a coprocessor.** It's an older version of
   the Marlin firmware shipped as a ride-along in the OTA (for
   recovery or as the "current" firmware before an OTA). We confirmed
   this by comparing ARM reset vectors — identical codebase, two
   versions. See `docs/marlin/anker-custom-mcodes.md` §ΔVERSION.

5. **No compatibility matrix is enforced by Anker.** `upgrade_app`
   strings have no version-matching logic. Anker ships whole
   version-locked bundles and trusts the bundle. Our OTA should do
   better: a per-component manifest with compatibility ranges.

6. **Anker's OTA doesn't check printer state** before flashing.
   No `is_printing?`, no `nozzle_cool_enough?`, no `battery_ok?`.
   The only state variable is `UPDATE_STEP_IDLE` (= "we're not
   already updating"). Our OTA MUST do better than this.

7. **Our patched `upgrade_app` bypasses the per-component RSA
   signature check**, but the RSA key-wrap on the bundle itself
   is still live. If we repurpose Anker's pipeline, we need to
   produce bundles the printer can decrypt (RSA-OAEP-SHA1 wrap
   with the device's `upgrade.pub`). If we replace the pipeline
   entirely (our-requirements.md §3), we skip both.
