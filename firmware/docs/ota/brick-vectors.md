# Brick vectors per component

For every component our OTA might touch, what happens on failure and
how recoverable it is. Driven by what Anker's existing pipeline does
and what the hardware actually allows.

Risk ratings:
- **🟢 Fully recoverable** — a failed flash leaves the printer usable;
  recovery is software-only.
- **🟡 Recoverable with care** — software recovery exists but requires
  specific steps; if blown past, hardware intervention needed.
- **🔴 Hardware-only recovery** — a bricked write requires opening the
  case, SWD programmer, physical BOOT pins, or similar.

## Linux SoC (`x2000`)

**Risk: 🟢 Fully recoverable** via the dual-slot eMMC design.

| Failure | Effect | Recovery |
|---|---|---|
| Mid-write power loss to inactive slot (p3/p4) | Inactive slot has partial fw, active slot (where we're running) untouched | Next boot falls back to active slot; retry the OTA |
| Bad kernel in new slot | Boot fails, watchdog resets | **If** we've armed the "mark-boot-OK" watchdog in our OTA, bootloader auto-flips back. **If not**, printer boot-loops on new slot — need SPL recovery (or adb before maker_app comes up) |
| Corrupted ota pointer (p5) | Bootloader can't tell which slot to boot | Anker's SPL seems to default somewhere; worst case, SPL-write the pointer blob from `unmodified-backup/pristine_ota_pointer.bin` |
| **Bricked SPL / u-boot** (we never write LBA 0..2047) | Printer won't boot at all | Short BOOT pads, re-run `pyflash.py` with the saved `pre_gpt.bin` |

**Our OTA obligation:**
- Only ever write to the **inactive** slot. Never p1/p2 if we're on
  kernel, never p3/p4 if we're on kernel2.
- Flip the ota pointer only AFTER verifying the inactive slot's
  content md5 matches what we wrote.
- Arm a first-boot watchdog (details in `our-requirements.md` §5).
- Never touch LBA < 2048 (GPT + u-boot territory) without explicit
  intent.

## Marlin main firmware

**Risk: 🟡 Recoverable with care.** The Marlin board has a two-stage
bootloader that sits between us and total brick.

| Failure | Effect | Recovery |
|---|---|---|
| `xs_uart_send_connect` never gets a reply | Marlin stuck in some state; could be the running app not accepting the "reboot to boot" command | `xs_uart_send_reboot_backend_device` → bootloader comes up on its own in BOOT2 stage |
| Mid-write power loss | Marlin app region is partial; next boot stays in bootloader (BOOT2 checks app CRC) | Retry the OTA; Marlin sits in boot waiting for a connect from the host |
| Flashed firmware bricks on boot | Marlin app crashes, watchdog resets back to boot | Bootloader stays available; re-flash `boost_firmware.bin` (the N-1 version) as a rollback |
| `xs_uart_send_jump_to_marlin` fails | Marlin never jumps to app | Printer boots, maker_app will see no Marlin response on `/dev/ttyS5` → surface error, retry the jump |

**Our OTA obligation:**
- Always backup the current `marlin_firmware.bin` before writing a
  new one.
- After the flash, verify by querying Marlin for its version string
  (`M3004` or `echo:M3011 S0`) — if mismatch, flash the backup.
- Never leave Marlin in bootloader state — always complete with a
  `jump_to_marlin` or restore the backup.

## Marlin bootloader (`mlboot`)

**Risk: 🔴 Potential hardware-only recovery.**

| Failure | Effect | Recovery |
|---|---|---|
| Mid-write power loss during BOOT2 flash | BOOT2 is partial; depending on BOOT1's design, system may or may not survive | If BOOT1 retains its own flash-from-UART capability: retry via the same path. If not: **SWD required, case open** |
| mlboot v1 → v2 where v2 is broken | New BOOT2 can't bring up the app | Same as above |
| Bad flash write that corrupts BOOT1 | Total brick | STM32 built-in USB DFU via BOOT0 pin short + USB to the Marlin board. Means opening the case AND finding the USB-DFU pad |

**Why Anker gets away with it:** The flashing protocol flashes
`mlboot` while running in BOOT1, so BOOT1 can always retry if BOOT2
is broken. There's no obvious way to update BOOT1 itself via OTA —
which is a feature, not a bug.

**Our OTA obligation: do NOT flash mlboot at all.**

Decision 2026-12-08: the agent's OTA module **omits mlboot code
entirely**. Zero code = zero brick vector. Our bundle manifest
schema does not expose a `mlboot` component.

Reasoning:
- Our Marlin-main OTA writes through mlboot's existing
  `xs_uart_send_*` protocol. We're a CLIENT of mlboot; we don't
  need to be mlboot.
- Main-firmware signature is gated at the Linux side
  (`upgrade_app`, already patched), not inside mlboot.
- Replacing mlboot buys ~nothing against the catastrophic brick
  risk.

Any legitimate future need to flash mlboot (e.g. CVE in Anker's
bootloader) ships as a one-off standalone utility, deliberately
separate from the normal OTA pipeline.

## Nozzle main firmware

**Risk: 🟢 Fully recoverable** — the nozzle has its own bootloader,
just like Marlin's.

| Failure | Effect | Recovery |
|---|---|---|
| Mid-write power loss | Nozzle app region partial; nozzle sits in its own bootloader | Retry via Marlin gateway; same protocol; Marlin stays in bootloader during this |
| Flashed firmware bricks on boot | Nozzle crashes, rebooted into its bootloader | Re-flash a known-good version |
| Marlin-side gateway bug mid-transfer | Nozzle sees garbage data, aborts | Nozzle's bootloader stays active; retry |

**Our OTA obligation:**
- Keep a nozzle firmware backup, as Anker does.
- Before flashing, confirm Marlin is in bootloader mode via
  `xs_uart_send_connect` + response verification.
- After flashing, query `M3011 S1` to confirm the nozzle reports the
  new version string. If it reports the old one or no reply at all,
  re-flash the backup.

## Nozzle bootloader

**Risk: 🔴 Not reachable via OTA.** Anker doesn't ship nozzle
bootloader updates. If the factory nozzle bootloader is broken on a
given M5, we have no software remedy.

**Our OTA obligation:** Never try to flash this. It's not even a
component type in the pipeline.

## EEPROM / persistent config on Marlin

**Risk: 🟡 Logical brick (printer won't operate correctly) but
software-recoverable.**

Marlin's EEPROM stores:
- Nozzle probe threshold + fireproof ADCs (`M3003`)
- Bed level mesh
- PID constants (set at factory, modified by M301/M304/M3016)
- Steps/mm, max feedrates, accelerations
- TMC driver currents
- Z-probe offset
- Any custom kv blobs written via M3013 W

| Failure | Effect | Recovery |
|---|---|---|
| EEPROM wiped during flash | All config lost; printer reboots to Marlin defaults | Restore the values cached before the flash (M3003, M3035, M851, M420 S1) + redo a leveling cycle. Agent-managed. |
| Wrong `M3003` probe threshold | Probe triggers too early or too late; the nozzle can be driven into the bed | Re-send the value cached from this printer (see `docs/marlin/anker-custom-mcodes.md`). Never use another printer's. |
| Mismatched EEPROM layout across Marlin versions | Marlin fails EEPROM-crc check at boot; defaults load | Benign-ish; agent should notice (`crc 60890` message) and re-prime |

**Our OTA obligation:**
- Before flashing any new Marlin firmware, **read all persistent
  config via M-code queries** and cache it on the Linux side.
- After flashing, re-write the config via the appropriate M-codes.
  Yes, this means our OTA has to speak the full M3xxx config
  vocabulary.
- Handle EEPROM layout migrations explicitly when we eventually
  ship our own Marlin.

## Compatibility mismatch (not a brick, but a broken printer)

**Risk: 🟡 Printer runs but is non-functional until fixed.**

Scenarios:
- New rootfs expects a new M-code that old Marlin doesn't support
- New Marlin changes M-code semantics the rootfs relies on
- Nozzle firmware mismatch causes temperature misreporting

**Our OTA obligation:**
- Every bundle carries a `compatibility` section:
  ```yaml
  requires:
    marlin: ">=3.1.25, <=3.2.2"
    nozzle: ">=2.0.0"
  ```
- Agent refuses to install if current component versions fall
  outside the ranges.

## Power loss during the whole process

**Risk: 🟢 → 🔴 depending on timing.**

| When power dies | Effect |
|---|---|
| During stage 1 (download) | Nothing on-device changed; just an incomplete zip to delete |
| During stage 2 (unzip) | Partial files in `/usr/data/upgrade_tmp/` — clean up and retry |
| During stage 3 (staging) | Files in `/usr/data/upgrade/*.bin.tmp` or `*_backup` — the backup logic is the save |
| During stage 4, x2000 write | Inactive slot partial, active slot untouched → 🟢 |
| During stage 4, Marlin main fw write | Marlin stuck in bootloader → 🟡 — retry |
| During stage 4, mlboot write | Total brick risk → 🔴 |
| During stage 5 (reboot/jump) | Depends on which component — Marlin would retry cleanly, mlboot could still brick |

**Our OTA obligation:**
- Never flash mlboot (§Marlin bootloader). No confirmation unlocks it.
- Keep every step idempotent — a mid-stage failure must be
  recoverable by re-running from the latest completed step.
- Log every state transition to persistent storage so a cold-boot
  recovery can pick up where it left off.

## Summary

| Component | Risk | Default: flash in our OTA? | Backup required? |
|---|---|---|---|
| x2000 (Linux)       | 🟢 | **yes**, only when the system image changes | implicit (A/B slots) |
| marlin main         | 🟡 | **not before v1.00** | yes (keep prior binary) |
| **mlboot**          | 🔴 | **NEVER — not in schema** | n/a |
| boost (rollback)    | 🟢 | no (we build our own rollback story) | — |
| nozzle main         | 🟢 | **Phase 4+ only, not v1** | yes |
| nozzle bootloader   | 🔴 | never — not reachable anyway | — |
| mtbox / button      | 🟢 | if present on the unit | yes |
| calibr (data blob)  | 🟢 | yes          | yes |
| EEPROM (per Marlin) | 🟡 | yes (re-write after flash) | yes (read-and-cache before flash) |

Translation: until v1.00 the OTA ships only our programs and, rarely, the
Linux system image. Marlin and nozzle come later, if needed. Nozzle lands
Phase 4+ when there's a real reason (new hotend, bug fix). mlboot is
permanently excluded from our OTA schema.
