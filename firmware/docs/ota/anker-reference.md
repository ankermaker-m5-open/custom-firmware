# Anker's OTA pipeline — reference

What the stock M5 does when Anker pushes an update. Reverse-engineered
from:
- `/usr/bin/upgrade_app` (strings + structure)
- `/usr/bin/upgrade_cmd` (shows the IPC pattern)
- `/usr/data/log/upgrade_shell_script.log` (observed partial run)
- `/usr/data/log/maker_upgrade.log` (decrypted via `libzzlog` codec)
- The OTA zip payload we decrypted earlier

Every claim has source. `[BIN]` = string in the binary, `[LOG]` =
seen in a decrypted log line, `[INFER]` = reasoned from context.

## 1. Components in scope

The OTA framework knows about **nine component types**. Our M5 only
actually has three of them, but the pipeline's bookkeeping covers the
full set.

| Component | MCU | Scope on M5 | Filename in bundle |
|---|---|---|---|
| `x2000`   | Ingenic X2000 Linux SoC                | **present** — our main OS      | kernel + rootfs |
| `x2100`   | Alternate SoC (future M5 variant?)     | present in bundle strings only | n/a |
| `marlin`  | STM32F407VGT6 CCM — motion controller  | **present** — current v3.1.25  | `marlin_firmware.bin` |
| `mlboot`  | Same STM32 — bootloader half           | **present** — `V1.0.3`         | `mlboot_firmware.bin` |
| `boost`   | Older `marlin` codebase — same MCU     | **present** — current v3.1.25  | `boost_firmware.bin` |
| `nozzle`  | Small STM32 in the hot-end module      | **present** — current v2.0.3   | `nozzle_firmware.bin` |
| `button`  | Wireless button MCU? Unclear           | not on our unit (strings only) | `button_firmware.bin` |
| `mtbox`   | "Material box" — AMS-style? Unclear    | not on our unit (strings only) | `mtbox_firmware.bin` |
| `calibr`  | Calibration data blob (not a firmware) | present as data in bundle      | `calibr_firmware.bin` |

Source: upgrade_app `[BIN]` — paths `%s/{x2000,x2100,marlin,mlboot,
boost,nozzle,button,mtbox,calibr}/v%s/ota_update.{in,sig}`.

### "Boost" is older Marlin, not a coprocessor

Confirmed by comparing the ARM Cortex-M reset vectors of
`boost_firmware.bin` (v3.1.25) and `marlin_firmware.bin` (v3.2.2):
identical (`b0510020 e5c20008 85f90008 e5e10008`). Same codebase,
different version. "Boost" is Anker's internal name; think "staged
rollback copy."

## 2. Pipeline stages

The flow Anker runs end-to-end on receiving an OTA:

```
┌─────────┐ 1 ┌──────────┐ 2 ┌──────────┐ 3 ┌──────────┐ 4 ┌──────┐
│ Download│──►│ Decrypt +│──►│ Verify + │──►│ Flash    │──►│ Boot │
│ .zip    │   │ unzip    │   │ stage    │   │ per comp │   │ new  │
└─────────┘   └──────────┘   └──────────┘   └──────────┘   └──────┘
```

### Stage 1 — download the encrypted bundle

- Trigger: periodic `/v3/hub/ota/get_rom_version` poll from
  `maker_app_sample` [LOG]
- Server responds with `download_url` + `secret_key` (base64 of
  RSA-OAEP-SHA1 wrap of a 32-byte AES session key, encrypted with
  the device's `upgrade.pub`) [FINDINGS §4]
- Printer downloads to `/usr/data/upgrade/<name>.zip` (ciphertext).

### Stage 2 — decrypt + unzip

- `upgrade_app`:
  1. RSA-OAEP-SHA1 unwrap of `secret_key` using
     `/usr/config/upgrade/upgrade.key` → 32-byte AES-256 key.
  2. AES-256-CBC decrypt the zip with zero IV + the session key.
  3. Shell: `unzip <file> -o -d /usr/data/` → unpacks to
     `/usr/data/upgrade_tmp/v<N>/` [BIN — literal in `upgrade_app`
     string: `echo 3 > /proc/sys/vm/drop_caches && unzip %s -o -d
     /usr/data/ > /usr/data/log/unzip.log`]
  4. On failure: `unzip fail ,retry %d counts` — Anker retries.

The unpacked tree contains one directory per component with a
`v<version>/` subdir:

```
/usr/data/upgrade_tmp/v6/
├── x2000/v3.3.20/{ota_update.in, ota_update.sig, <...>}
├── marlin/v3.2.2/{ota_update.in, ota_update.sig, marlin_firmware.bin}
├── nozzle/v1.0.43/{ota_update.in, ota_update.sig, nozzle_firmware.bin}
├── boost/v3.1.25/{ota_update.in, ota_update.sig, boost_firmware.bin}
├── mlboot/v1.0.3/{ota_update.in, ota_update.sig, mlboot_firmware.bin}
├── button/.../..
├── mtbox/.../..
└── calibr/.../..
```

Also at the top level: `ota_config.in` — the master manifest.

### Stage 3 — verify + stage per component

For each component present:

1. Read `ota_config.in` entry: name, version, required md5
2. Read `<component>/v<ver>/ota_update.in` — per-component manifest
3. **RSA-PKCS1v15-SHA256 verify** of `ota_update.in` using
   `/usr/bin/fw_pub_key.pem`
   - **We patched `update_cfg_file_verify` to always return 1**, so
     any bundle we produce passes without signing. See
     `firmware/modified/README.md` §upgrade_app.
4. Compute md5 of the firmware binary, compare to manifest value
   - Error strings: `read %s config file MD5 value failed`,
     `%s ota firmware md5 value check error` [BIN]
5. **Back up the existing on-device firmware** to
   `/usr/data/upgrade/upgrade_<component>_firmware_backup` before
   anything gets written [BIN]
   - Errors: `marlin upgrade file backup failed`,
     `nozzle upgrade file backup failed`, etc.
6. Move the new binary to `/usr/data/upgrade/<component>_firmware.bin`
   (via a `.tmp` + rename for atomicity)
7. Touch a trigger flag: `/usr/data/upgrade/upgrade_<component>`

Only after all components stage successfully does the actual flash
loop start.

### Stage 4 — flash per component

Each component has its own handler, picked up by
`sub_device_updater_thread` [BIN]. The handlers vary:

#### x2000 (Linux SoC) — the kernel+rootfs case

- Written directly to the **inactive eMMC slot**
  - kernel → `/dev/mmcblk0p3` (`kernel2`) if we're on slot 1
  - rootfs → `/dev/mmcblk0p4` (`rootfs2`) if we're on slot 1
- After writing both, flip `/dev/mmcblk0p5` (the ota pointer) to
  `ota:kernel2\n` [confirmed earlier]
- Reboot via `reboot(2)`

#### Marlin main firmware — the UART bootloader case

The Marlin board has a two-stage bootloader (`ANKER_V8111_BOOT_V1.0.3`
+ `enter boot2`). Flashing the main app firmware goes through the
"stay in boot" bypass:

1. `xs_uart_send_stop_update` — tell any in-progress update to
   abort
2. `xs_uart_send_reboot_backend_device` — reboot Marlin to its
   bootloader
3. Listen for the handshake...
4. `xs_uart_send_connect` → MCU answers
5. `xs_uart_send_stay_in_boot` — do NOT jump to the (possibly
   out-of-date) app
6. `xs_uart_send_upgrade_fw_type` — "I will send marlin main fw"
7. `xs_uart_send_upgrade_start` — prepare to receive
8. `xs_uart_send_key_data` — session key for this flash session
   (RC4 key? see stage 6 below)
9. Loop:
   - `xs_uart_send_once_fw_data_cmd` — "next block is N bytes"
   - `xs_uart_send_once_fw_data` — the block
   - `xs_uart_send_crc16_data` — 16-bit CRC over the block
   - `xs_uart_receive_response_is_check` — wait for ack
   - On `xs_uart_receive_response_is_repeat` — resend that block
10. `xs_uart_send_last_data` — final block marker
11. `xs_uart_send_upgrade_complete` — tell MCU we're done
12. `xs_uart_send_jump_to_marlin` — jump to the new app

Packet types (the on-wire codes): `GCP_CMD_00_CONNECT`,
`GCP_CMD_01_BOOT_START`, `GCP_CMD_02_BOOT_FW_BLOCK`,
`GCP_CMD_03_BOOT_END`, `GCP_CMD_05_BOOT_RESET`. Framing +
CRC computed via `gcp_msg_pack` / `gcp_msg_check` / `gcp_calc_check`
[BIN].

The host-side state machine moves: `UPDATE_STEP_IDLE → CONNECT →
START → SEND_DATA → SEND_DATA_LOOP → COMPLETE → 2ND_BOOT` [BIN].

#### mlboot (Marlin bootloader) — extra careful

Same wire protocol as above, but with `upgrade_fw_type = mlboot`
instead of `marlin`. Critical difference: **if this flash fails
partway, the Marlin board has no bootable code left**. Would require
SWD programming through the case.

The mlboot file flows through the SAME flag
`/usr/data/upgrade/upgrade_mlboot` and the SAME state machine.
The two-stage bootloader (`enter boot2`) is specifically designed
so that the BOOT1 (stage 1) part can flash BOOT2 — if BOOT1 itself
needed updating, you'd have to use STM32 built-in DFU (USB) with
the BOOT0 pin shorted. That's probably why Anker ships a single
`mlboot_firmware.bin` that updates boot2 while boot1 stays fixed.

#### boost — same protocol as marlin, different target version

Flashed via the same xs_uart path but labeled with the `boost`
firmware type. Serves as a rollback firmware.

#### nozzle — via Marlin gateway

The nozzle STM32 has no direct wire to the Linux SoC. The Marlin
board acts as a UART relay:

1. Linux side sends `xs_uart_send_upgrade_fw_type` with
   `upgrade_fw_type = nozzle`
2. Marlin board (in bootloader mode) forwards all subsequent
   GCP_CMD_* packets out to its secondary UART → nozzle's UART
3. Nozzle enters its own bootloader (via its own stay_in_boot
   handshake)
4. Nozzle receives + writes
5. On `COMPLETE`, nozzle jumps to app and Marlin returns to its own
   bootloader

The host-side state machine is the same; only the Marlin board's
behavior changes — it becomes a transparent repeater.

#### button / mtbox / calibr — not present on our M5

Same shape as the others, routed per flag. Our unit's probe
confirms nozzle but doesn't show these.

### Stage 5 — boot into the new firmware

For x2000: already handled by the pointer flip + reboot(2).

For Marlin / nozzle / mlboot: `xs_uart_send_jump_to_marlin` tells
the just-flashed MCU to jump out of the bootloader into the new app.
No equivalent of "A/B slot" at the MCU level — the write is
destructive. The ONLY recovery is the on-disk
`upgrade_<comp>_firmware_backup` file, re-flashed via the same
protocol.

## 3. The "boost" rollback

If the OTA for Marlin fails or produces a bricked main firmware,
Anker's OTA will flash `boost_firmware.bin` (the PRIOR Marlin
version, still a working firmware). This is the mechanism behind the
component name: `boost` is literally a safety-net firmware Anker
ships alongside the current Marlin.

For our replacement, we might emulate this: ship the last-known-good
Marlin firmware as part of every OTA, use it as the rollback target
if a new Marlin main fw misbehaves after one boot.

## 4. What Anker does NOT do (gaps we must close)

[BIN: upgrade_app strings have no occurrences of the following]

- No **printer-state check** before flashing. No "are we printing?",
  no "is the nozzle hot?". If an OTA lands mid-print, Anker will
  fire it anyway. The `UPDATE_STEP_IDLE` guard is only "not already
  updating," not "safe to update."
- No **battery / UPS / power-stability check.** A power cycle
  during stage 4 can brick any sub-MCU that's mid-write.
- No **compatibility-matrix check.** `upgrade_app` has no strings
  for "incompatible versions" or "require marlin >= 3.1". Anker
  relies on bundling matched versions; a hand-rolled partial
  update could leave the system inconsistent.
- No **rollback trigger.** Once the OTA finishes, the new firmware
  owns the slot. There's no "boot into new, confirm, else revert."
  (The dual-slot eMMC + ota pointer is the closest, and even that
  only ping-pongs on explicit pointer writes.)
- No **nozzle bootloader update.** Only the main nozzle firmware
  is flashable — the nozzle's own bootloader is cast in factory
  stone. Not a gap per se; a design choice.

## 5. File-level artifacts at each stage

For reference during our own implementation:

```
Stage 1:  /usr/data/upgrade/<name>.zip           ciphertext bundle

Stage 2:  /usr/data/log/unzip.log                unzip output
          /usr/data/upgrade_tmp/v6/<comp>/v<v>/  unpacked per-comp dir

Stage 3:  /usr/data/upgrade/<comp>_firmware.bin.tmp  staging
          /usr/data/upgrade/<comp>_firmware.bin      ready-to-flash
          /usr/data/upgrade/upgrade_<comp>_firmware_backup  pre-update copy
          /usr/data/upgrade/upgrade_<comp>              trigger flag

Stage 4:  /usr/data/log/maker_upgrade.log        decrypted via libzzlog
          /usr/data/log/upgrade_shell_script.log the shell wrapper's log
          /usr/data/upgrade/ota_config.in        master manifest
          /usr/data/upgrade/ota_marlin.in        per-comp copy
          /usr/data/upgrade/ota_boost.in         per-comp copy
```

Our replacement doesn't need to preserve these paths — but
understanding them lets us debug Anker's OTA if a user runs it
alongside ours (e.g., during the transition period when both
upgrade pipelines coexist on the printer).
