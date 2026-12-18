# Anker's GPL Marlin patches

Anker published GPL source for their M5 Marlin firmware at
`github.com/eufymake/eufyMake-Marlin`. These three `.patch` files are
their modifications on top of mainline Marlin 2.0.x for firmware
version **v3.0.75** — the baseline we used for pin-map verification
and for understanding Anker's custom M-codes.

**Copied from:** `ankermake-m5-protocol (github.com/Ankermgmt/ankermake-m5-protocol) documentation/firmware/`

## Files

| File | What it changes | Size |
|---|---|---|
| `added-files.patch` | Brand-new files Anker added — `anker_align.cpp` (dual-Z align), bed-mesh helpers, firmware-update entry points, board config | 548 KB |
| `modifications.patch` | Changes to stock Marlin files — Configuration.h / Configuration_adv.h / pins/* / module internals | 392 KB |
| `platformio.patch` | Build-system changes — board definition, flags, upload target | 2 KB |

## How we used these

1. Cross-reference: find the custom M-code implementations
   (`M3003`, `M2024`, etc.) for the catalog at
   `../../docs/marlin/anker-custom-mcodes.md`.
2. Extract the pin map: `pins/pins_ANKER_V8111_V0_4.h` is the
   source of truth for the STM32F407VGT6 pin assignments we use in
   `../../docs/marlin/configuration-vs-upstream.md`.
3. Extract motion + thermal constants (microstepping, acceleration
   limits, PID autotune values, stall thresholds).

**What these patches DON'T contain** (Anker didn't publish):

- Post-DVT additions: `M4807` / `M4808` semantics,
  `Y_CURRENT_HOME = 1546 mA` mid-cycle boost. These are
  known-unknowns documented in TO-DO as non-blockers.
- EEPROM-tuned deltas: E steps/mm, E feedrate, LIN_ADVANCE K. All
  are behaviorally replayable via `M503` reads on your running
  printer.
- Firmware **binary**. Reconstructing the stock binary requires
  applying these patches to Marlin 2.0.x and building with Anker's
  PlatformIO environment.

## Reproducible build (if you want stock-equivalent Marlin bits)

```bash
# 1. Mainline Marlin 2.0.x base
git clone --branch 2.0.x https://github.com/MarlinFirmware/Marlin.git
cd Marlin

# 2. Apply Anker's patches in order
patch -p1 < .../anker-gpl-marlin-patches/platformio.patch
patch -p1 < .../anker-gpl-marlin-patches/added-files.patch
patch -p1 < .../anker-gpl-marlin-patches/modifications.patch

# 3. Set the MARLIN_F4x7Vx variant + ANKER_MAKE_F4 PlatformIO env
# 4. platformio run -e ANKER_MAKE_F4
```

Expected output: a `.bin` firmware image equivalent to stock v3.0.75.

**Caveat:** this builds v3.0.75, which is older than current stock.
Later Anker releases (v3.1.x, v3.3.x) have more additions that
aren't in the GPL drop.

## Why we didn't fork Marlin (yet)

Per our roadmap, the Marlin firmware stays UNMODIFIED in Phase 1.
The custom work is all Linux-side. Forking Marlin is a Phase 7
item (post-MVP) because:

- Marlin side is stable + works; no bugs we need fixed urgently.
- Anker's custom M-codes are preserved + fully catalogued already.
- Flashing the Marlin board is a brick vector (though recoverable
  via UART). Not worth the risk for marginal gains.

See `../../docs/marlin/configuration-vs-upstream.md` for the full
pin map + config reference.

## License

Marlin is GPLv3. Anker's additions follow the same license, hence
the public patch drop. If you modify + redistribute, your fork is
also GPLv3.
