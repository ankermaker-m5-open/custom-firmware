# AnkerMake M5 firmware: Marlin base, patches and nozzle-board protocol

> Sections 1–7 (Marlin and the nozzle protocol) are current. **Sections 9–11
> predate the teardown and are partly wrong:** the SoC is an X2000, and the OTA
> package has since been decrypted. See `FINDINGS.md`.

Source analysed: <https://github.com/eufymake/eufyMake-Marlin> (`release_marlin2.0/maincode`),
HEAD `bf02972`, build label `V8111_V3.0.75`.
Everything below comes from reading that source. **It has not been checked against a shipping
binary or against the printer.** Items marked *(inferred)* are my reading, not stated in the code.

## 1. Marlin base

| | |
|---|---|
| Declared version | `MARLIN_HEX_VERSION 02000901` (2.0.9.1), a stale label |
| Real base | upstream `bugfix-2.0.x` at about **2021-09-12**, commit `2e9f819d5` ("Improve Tramming Wizard usability (#22672)") |
| How determined | blob-hash match of Anker `src/` against upstream history. 1,847 files are identical at that commit and the match count falls off on both sides. The true fork point may be a few commits either side. |
| MCU | STM32F407VGT6, with a GD32F407VGT6 option (`ANKER_Config.h`) |
| Board | `BOARD_ANKER_V8111_V0_4`, boards V0.2 / V0.3 / V0.5 (`MAIN_BOARD_VERSION`) |
| PlatformIO env | `ANKER_MAKE_F4` |
| Config | `Marlin/Configuration/V8111-5X/ANKER/DVT/Configuration{,_adv}.h` |
| Pins | `Marlin/src/pins/stm32f4/ANKER-5X/pins_ANKER_V8111_V0_4.h` |

## 2. Patches

Generated against upstream `2e9f819d5`. Line endings are normalised (Anker's tree has CRLF files).
Apply to a clean checkout of that commit:

```sh
git clone https://github.com/MarlinFirmware/Marlin.git && cd Marlin
git checkout 2e9f819d5
git apply --whitespace=nowarn /path/to/anker-m5-v3.0.75-modifications.patch
git apply --whitespace=nowarn /path/to/anker-m5-v3.0.75-added-files.patch
git apply --whitespace=nowarn /path/to/anker-m5-v3.0.75-platformio.patch
```

| File | Contents |
|---|---|
| `anker-m5-v3.0.75-modifications.patch` | 104 existing upstream files that Anker edited (about 6.7k changed lines in `src/`). |
| `anker-m5-v3.0.75-added-files.patch` | 53 Anker-only files: `feature/anker/*`, `feature/interactive/*`, `gcode/anker_gcode/*`, `inc/ANKER_Config.h`, the STM32F4 pin file, the `Configuration/` tree and others. |
| `anker-m5-v3.0.75-platformio.patch` | `platformio.ini`. |

I applied all three to a clean upstream tree and the result matched Anker's tree (ignoring CR) in
every file except the points below. The patches have not been compiled.

- `src/feature/interactive/M3011_3100.h` is an empty file. A diff can't express that, so `touch` it.
- The patches don't delete files that exist only upstream: `Marlin/Configuration.h`,
  `Marlin/Configuration_adv.h` (Anker moved its configs into `Marlin/Configuration/`) and
  `src/lcd/dwin` (Anker has `src/lcd/e3v2`).
- `buildroot/`, `ini/`, the PlatformIO board JSON and the vendored `arduinolib_framework-arduinoststm32`
  were not diffed. The last one is a separate directory in the vendor repo and is needed to build.

Where the changes are largest (changed lines): `temperature.cpp` 1143, `motion.cpp` 692,
`stepper.cpp` 666, `queue.cpp` 382, `probe.cpp` 321, `G28.cpp` 274, `planner.cpp` 217,
`gcode.cpp` 198, `MarlinCore.cpp` 151.

## 3. Serial links on the mainboard

From `Configuration.h` (DVT):

| Marlin port | Baud | Role |
|---|---|---|
| `SERIAL_PORT 1` | 1,000,000 | Host-style G-code/echo (`MYSERIAL1`). Used for some `echo:` replies and `ANKER_V8111_HW_..` version strings. |
| `SERIAL_PORT_2 3` | 1,000,000 | The main status/command channel (`MYSERIAL2`). Most `echo:` and `TempErrorCode:` output goes here. *(inferred: the link to the Linux/Ingenic board. `protocol.h` defines `GCP_MODULE_00_INGENIC`.)* |
| `SERIAL_PORT_3 4` | 115,200 | **Nozzle board** (`MYSERIAL3`). `uart_nozzle_init()` calls `MYSERIAL3.begin(115200)`. A source comment says "rx from uart6", so check how port 4 maps to a physical USART in the STM32 HAL before wiring anything. |

Nozzle-board control pins (`pins_ANKER_V8111_V0_4.h`, `NOZZLE_AS_PROBE`):

| Signal | Pin | Notes |
|---|---|---|
| `NOZZLE_BOARD_PWR_PIN` | PC5 | Active HIGH. The mainboard power-cycles the nozzle board with this (LOW 100 ms, then HIGH). |
| `PROVE_CONTROL_PIN` | PC10 | Active HIGH (`PROVE_CONTROL_STATE`). Used by the old-board path. |
| `HEATER_0_PIN` | PE5 | Open-drain, `HEATER_0_INVERTING`. Driven HIGH to cut the 24 V heater supply and LOW to enable it. |
| `HEATER_EN_PIN` | PC2 | Active HIGH, if `HEATER_EN_CONTROL` is enabled. |
| `HEATER_BED_CTRL_2_PIN` | PB12 | Second bed-heater control. Driven LOW on a fatal hotend MOS fault. |
| `Z_MIN_PROBE_PIN` | PB0 or PD1 | Depends on the board variant. |

Default nozzle-board parameters: threshold 400 (`ANKER_NOZZLE_BOARD_DEFAULT_THRESHOLD`),
fireproof ADC defaults 195 and 195. The comment on those says "195 = 70 C, 208 = 60", and the
meaning is not documented elsewhere.

## 4. There are two nozzle-board protocols

The firmware supports two generations of nozzle board and picks between them at boot:

- **NEW**: binary "GCP" framing (section 5). Board type is `NOZZLE_TYPE_NEW`.
- **OLD**: ASCII line protocol with CRC-8 (section 6). The code calls it `stm8s`
  (`"nozzle->stm8s"`), so the board has an STM8S MCU *(inferred)*.

Detection (`uart_nozzle_rx_nozzle_board_mux`): `nozzle_board_type` defaults to NEW. If no valid GCP
frame has arrived from the nozzle within 2 s while uptime is still under 5 s, it switches to OLD.
Any valid GCP frame (`0x20` or `0x24`) sets it back to NEW. The `IS_new_nozzle_board()` checks in
`M3001`–`M3003`, `M3005` and the probe code branch on this.

Compile-time: `ADAPT_DETACHED_NOZZLE 1` enables the GCP code. `ANKER_NOZZLE_BOARD` and
`ANKER_MAKE_API` enable the legacy code.

## 5. NEW nozzle protocol (GCP)

Files: `feature/interactive/gcp.{h,c}`, `gcp_parser.{h,c}`, `protocol.h`,
`uart_nozzle_tx.{h,cpp}`, `uart_nozzle_rx.cpp`. Transport is 115200 baud, presumably 8N1
*(inferred: the code only calls `begin(115200)`)*.

### Frame

All multi-byte fields are little-endian. Header is 8 bytes, then content.

| Offset | Size | Field |
|---|---|---|
| 0 | 1 | magic0 = `0xAA` |
| 1 | 1 | magic1 = `0x55` |
| 2 | 2 | content_len (max 1024) |
| 4 | 1 | bits 0–2 = type, bits 3–7 = version (always 0) |
| 5 | 1 | check |
| 6 | 1 | low nibble = src module, high nibble = dst module |
| 7 | 1 | cmd |
| 8 | n | content |

**check** = 8-bit sum of bytes 0, 1, 2, 3, 4, 6, 7 and all content bytes. Byte 5 is excluded.
Total frame length is `content_len + 8`.

Types: `0x01` QUERY, `0x02` SET, `0x03` NOTIFY, `0x04` CMD, `0x05` ACK.
Modules: `0x00` INGENIC, `0x01` MARLIN, `0x02` NOZZLE, `0x03` MATERIAL.

Parser: byte-wise state machine. It resets to "waiting for magic0" if more than 10 ms passes between
bytes (`max_interval_ms = 10`). A frame with a bad checksum is silently dropped. Marlin ignores
frames whose src is not NOZZLE or whose dst is not MARLIN.

A minimal frame to check against, `GET HW/SW version` from Marlin (type CMD, no content):
`AA 55 00 00 04 48 21 24`, where the check is `AA+55+00+00+04+21+24 = 0x148`, truncated to `0x48`, and `0x21` is
src 1 / dst 2. *(I derived this by hand from the code. It has not been captured from a device.)*

### Commands

Direction: M→N is Marlin to nozzle, N→M is nozzle to Marlin. Content layouts for rows marked
"—" are not used in the code I read.

| Cmd | Name | Dir | Type | Content |
|---|---|---|---|---|
| `0x20` | MSG_GET | M→N | ACK | Sent every **100 ms** by a soft timer (the heartbeat and temperature poll). `[0]=1`, `[1..2]`=target hotend °C (u16), `[3..4]`=fan speed (u16). |
| `0x20` | MSG_GET | N→M | — | `[1..2]`=current hotend temp (u16), fed to `setCurrentHotend`. Marks the board as NEW. |
| `0x21` | PROBE_SET | M→N | SET | `[0..1]`=probe threshold (u16). |
| `0x22` | LOG_UPLOAD | N→M | — | `[0..3]` sys_err bitmask, `[4..5]` rst_flg, `[6..7]` adc_raw, `[8..9]` adc_ave, `[10..11]` temp_now, `[12..13]` temp_target, `[14..15]` pid_out, `[16..17]` probe_threshold, `[18..21]` oci_total_count. A report with rst_flg > 2, \|temp_tg\| > 400 or oci count > 10000 is discarded. |
| `0x24` | HWSW_VER | M→N | CMD | none |
| `0x24` | HWSW_VER | N→M | — | `[0..2]` HW version x.y.z, `[3..5]` SW version x.y.z. |
| `0x28` | ENV_T_ALARM | N→M | — | `[0]==1` starts a 5 s MOS-fault timer. Marlin immediately drives `HEATER_0_PIN` HIGH (24 V off). |
| `0x29` / `0x30` | SN_WRITE / SN_READ | both | — | Serial number, 16 ASCII bytes. Driven by `M3013`. |
| `0x33` / `0x34` | LEVELING_VAL_WRITE / READ | both | SET | `[0..1]` i16 probe leveling value. Driven by `M3020`. |
| `0x36` | NOZZLE_POWER_ON | N→M | — | Nozzle rebooted. Marlin re-asserts `NOZZLE_BOARD_PWR_PIN` and enables the heater. |
| `0x40` | GET_PROBE_VALUE | M→N | SET | none |
| `0x41` / `0x42` | SHOW_ADC_VALUE_ON / OFF | M→N | SET | none |
| `0x43` | PID_AUTO_TURN | M→N | SET | `[0..1]` temp (u16), `[2..3]` cycles (u16). **`0x43` is also reused for `AUTO_OFFSET_START` below.** |
| `0x44` | AUTO_OFFSET_START | M→N | CMD | none. In `protocol.h` the macro is misnamed `GCP_CMD_43_AUTO_OFFSET_START` but its value is `0x44`. |
| `0x45` / `0x46` | M3001_DEAL / M3002_DEAL | both | CMD | M→N: none. N→M: `[0..3]` i32 init/current strain-gauge ADC value. |
| `0x47` | DEBUG_LOG | both | CMD | `[0]`=status/enable. |
| `0x48` | POINT_TYPE | M→N | CMD | `[0]`=point number, `[1]`=type (G28 / G29 / G36). |
| `0x49` | PRODUCTION_MODE | M→N | CMD | `[0]`=parm, `[1]`=mode (normal or test). |
| `0x4A` | OVERPRESSURE | N→M | — | `[0]` state, `[1..4]` initial, `[5..8]` raw, `[9..12]` filtered, `[13..16]` diff (i32 each). |
| `0x4B` | CLOGGED_NOZZLE | both | CMD | M→N cancel: `[0]=type,[1]=clear`. M→N config: `[0]=type,[1]=enable,[2..5]=threshold`. N→M: `[0..1]` count, `[2..5]` trigger ADC. |
| `0x4C` | ACTION_LOG | N→M | — | `[0]` probe action, `[1..4]` threshold, `[5..8]` current ADC, `[9..12]` initial ADC. |
| `0x4D` | PROBE_ACK | N→M | — | `[0]` probe action type, `[1..4]` current ADC, `[5..8]` initial ADC. |
| `0xF0` | LED_IO_CTRL | M→N | CMD | — |
| `0xF1` | TEMP_IO_CTRL | M→N | CMD | — |
| `0xF2` | MODEL_FAN_IO_CTRL | M→N | CMD | — |
| `0xF3` | LED_TEST | M→N | CMD | — |
| `0xF4` | HEATER_FAN_IO_CTRL | M→N | CMD | `[0]`=1 on (M106) or 0 off (M107). |
| `0x00`–`0x03` | CONNECT, BOOT_START, BOOT_FW_BLOCK, BOOT_END | — | — | Defined in `gcp.h` for firmware upload to the nozzle board. **Not used anywhere in the Marlin source.** |

Cross-checks and caveats:
- The `0x22` field layout is read from the parse code and I haven't confirmed it on a device.
- `0x20` N→M carries the *current* temperature at bytes 1–2 with the first byte unused by Marlin.
  *(inferred: byte 0 is a flag.)*
- `MSG_GET` from Marlin is the only periodic traffic. Anything the nozzle sends also resets the
  disconnect timer.

### Supervision and fault handling (Marlin side)

- **Silence for >5.5 s** triggers a reset cycle: nozzle power is dropped for 100 ms and restored.
  This runs on the first two failures. On the third to fifth, Marlin reports
  `echo:M3005,1` and `Err:disconnect with nozzle`, sets the hotend temperature to 0 and cuts nozzle
  power and the heater. Beyond the fifth, it stays off.
- **`sys_err` bits** in `0x22` (bit number = the macro value):

| Bit | Meaning | Marlin reaction (`TempErrorCode`) |
|---|---|---|
| 3 / 4 | OCI MOS input low / high | bit 4: "Demage:1 hotend", sets `fatal_err`, heater off (1000) |
| 5 / 6 | heater fan active / inactive | message only |
| 7 / 8 | model fan active / inactive | message only |
| 0x10 | ADC range exceeded | message only |
| 0x11 | temp above max | `max_temp_error` (1004) |
| 0x12 | temp below min | `min_temp_error` (1003) |
| 0x13 | 20 s heat timeout | `heater_temp_error` (1005) |
| 0x14 | 60 s heat timeout | `heater_temp_error` (1006) |
| 0x15 | temp dropped 5 °C | `heater_temp_error` |
| 0x16 | thermal runaway | `heater_temp_runaway` (1007) |
| 0x17 | slide-window error | `heater_temp_error` (1008) |
| 0x18 / 0x19 | segment / segment total-time error | `heater_temp_error` (1010) |
| 0x1A | temperature shock | `heater_temp_runaway` (1009) |

## 6. OLD nozzle protocol (ASCII, STM8S)

File: `feature/anker/anker_nozzle_board.{h,cpp}`. 115200 baud on `MYSERIAL3`.

### Line format

Marlin to nozzle: `<CMD> [arg] *<crc>\n`, where the text before `*` includes a trailing space.

```
M3003 400 *<crc>\n
```

CRC input is the ASCII text `"<CMD> [arg] "` including that trailing space and excluding the `*`
and the digits. The CRC is printed in **decimal**. The routine in the source:

```c
#define FACTOR (0x107 & 0xFF)          /* = 0x07 */
unsigned char crc8(unsigned char *p, unsigned int len) {
    unsigned char crc = 0;
    while (len--) {
        crc ^= *p++;
        for (int j = 8; j > 0; j--) {
            crc <<= 1;
            if (crc & 0x80) crc ^= FACTOR;
        }
    }
    return crc;
}
```

This is **not the standard CRC-8 (poly 0x07)**: it tests bit 7 *after* the shift. Reimplement it
exactly as written. Maximum command length is 25 characters (`TX_BUF_SIZE` 32 minus 6).

Note that the transmit path also writes the line with an extra `\n` (`"%s\n"` applied to a buffer that
already ends in `\n`), so the nozzle sees a blank line after each command. *(inferred from
`anker_nozzle_board_tx_deal` case 12 and `tx_cmd_ring_buf_add`.)*

### Commands (Marlin → nozzle) and expected replies

Replies are free-form lines matched with `strstr`. The reply to a command must contain the same
keyword, and the `OK` forms below mean success.

| Cmd | Arg | Reply | Meaning |
|---|---|---|---|
| `M3001` | none | `M3001 <n>` | Read initial strain-gauge ADC value. |
| `M3002` | none | `M3002 <n>` | Read current ADC value. |
| `M3003` | `<threshold>` | `M3003 OK` | Set probe trigger threshold. Sent at init with default 400. |
| `M3004` | none | `M3004...` | Get fan info. |
| `M3005` | `<n>` | `M3005 OK` | Set number of fan PWM channels. |
| `M3006` | `<num> <adc> <pwm>` | `M3006 OK` | Set a fan PWM point. |
| `M3007` | none | `M3007...` | Get fireproof info. |
| `M3008` | `<adc0>` | `M3008 OK` | Set fireproof ADC 0. |
| `M3009` | `<adc1>` | `M3009 OK` | Set fireproof ADC 1. |
| `M3010` | none | `M3010 OK` | Leave the "TXRX" configuration mode. After this ACK Marlin **closes** the serial port. |

Unsolicited nozzle → Marlin lines: `software_version: <x.y.z>` (sent after a nozzle boot) and
`heartbeat [<x.y.z>]`. A nozzle running software below 2.0.5 is not checked for heartbeats.

### Marlin-side state machine (`tx_deal`)

1. **Init (step 0 to 3):** queue `M3003 <thr>`, power-cycle the nozzle (`power_reset`), open the port.
   Then queue `M3010`. (Steps 1 and 2 would send `M3008`/`M3009` but the step jumps from 0 to 3, so by
   default the fireproof values are **not** sent at init. *(inferred from the code flow.)*)
2. **Send (step 10 to 13):** pop one command from a 16-slot ring, wait 100 ms, write it, then wait up
   to 2 s for a reply containing the same keyword.
3. **Retry:** on timeout, retry up to 3 times, then flag `com_abnormal_flag`, set `tx_init_flag = 0`
   and restart at step 0.
4. **Heartbeat (software >= 2.0.5):** expects a `heartbeat` line at least every 10 s. Missing it sets
   `heartbeat_abnormal_flag` and emits `echo:M3005,1`. When it recovers, Marlin re-sends `M3003 V<thr>`.
5. Any thermal watchdog error (`ANKER_TEMP_WATCH`) powers the nozzle board off.

### Host-side G-codes that talk to the nozzle

| G-code | Behaviour |
|---|---|
| `M3001` / `M3002` | Read initial / current ADC. NEW: sends GCP `0x45`/`0x46`. OLD: queues `M3001`/`M3002`. |
| `M3003 [V<thr>] [A<adc0>] [B<adc1>]` | Set or read threshold and fireproof values. Saves settings, power-cycles the nozzle. NEW board just replies `OK`. |
| `M3004` | Print `echo:M3004 <nozzle sw version>`. |
| `M3005` | Print `echo:M3005,<heartbeat_abnormal>`. |
| `M3009 L<len> [C<crc32>]` | Bootloader CRC32 check over flash from `0x08000000` (max length `0xC000`). |
| `M3011 S0 / S1` | S0: Marlin bootloader version string read from `0x0800D000`. S1: query nozzle HW/SW (GCP `0x24`). |
| `M3013 W<sn> / R0` | Write or read a 16-byte serial number on the nozzle board. |
| `M3015 S<x>` | Heater-fan IO control. |
| `M3020 [V<n>]` | Set or read the probe leveling value (NEW boards only). |
| `M3030 [C<c>] [T<t> P<p>]` | Set nozzle debug-log status, or tell the nozzle which point type is being probed. |
| `M3031 [U<mode>] ...` | Production-test mode switch. |
| `M3034 [C] [S] [T]` | Clogged-nozzle detection settings. |

## 7. What this means for a replacement firmware

1. A replacement needs to talk to a nozzle board that *itself runs firmware* (strain-gauge ADC, hotend
   PID and temperature safety, heater MOS monitoring). Marlin only sends the target temperature and fan
   speed every 100 ms, and the nozzle board closes the loop. If the nozzle board is not driven within
   about 5.5 s, the stock firmware assumes a fault and cuts power to it.
2. The nozzle-board **bootloader commands (`0x00`–`0x03`) exist but are unused**, so there is no
   evidence in this source of how, or whether, the nozzle board can be reflashed from the
   mainboard.
3. Probing is done by the nozzle board (threshold-based strain gauge), not by a switch. The probe
   result reaches Marlin as `0x4C`/`0x4D` messages and an endstop signal on `Z_MIN_PROBE_PIN` *(inferred)*.
   Modern Marlin's probe code would need a port of `anker_probe.cpp` and the `0x4x` message handling.
4. The 24 V hotend supply is cut by Marlin on a nozzle fault (`HEATER_0_PIN`, open drain). Keep this
   behaviour: it is the safety path.

## 8. Not covered yet

- The Linux-board (Ingenic) protocol on `MYSERIAL2`. Only what Marlin prints on that port is visible
  here.
- The `anker_*` motion, probing and Z-offset logic.
- Real traffic captures. Everything here comes from source and needs checking with a logic analyser on
  the nozzle UART before anyone relies on it.

## 9. Real OTA package (queried 2026-11-25)

`ota_get_rom_version` (hub API v2, `device_type=V8111`) still works and returns:

| | |
|---|---|
| `rom_version_name` | `3.3.20_3.2.2`, `force_upgrade: true` |
| Package | `ANKER_5X_V3.3.20_3.2.2_202412052039.zip`, 58,628,144 bytes, built 2024-12-05 |
| URL | `https://public-make-moat-us.s3.amazonaws.com/security/yd97lrz3joDrLxCU/ANKER_5X_V3.3.20_3.2.2_202412052039.zip` (public, no auth) |
| MD5 | `013e4d94dca1e3c92ef9fe2b7d81f254`, verified after download |
| `secret_key` | 128 bytes (base64), presumably an RSA-1024 ciphertext wrapping the package key *(inferred)* |

- The file is **not a readable zip**: no ZIP magic, entropy 8.00 bits/byte over the first MiB. It is encrypted.
- The published Marlin source is `V3.0.75`, and the shipping firmware is `3.3.20_3.2.2`. The two version
  schemes may not correspond, but the published source is at least a year older than this build.
  Treat sections 1 to 6 as describing an older release until the package can be opened.
- Not yet established: the package format and cipher, who holds the key (it must be on the printer or in the
  AnkerMake app, since the printer decrypts it), and whether the package contains the mainboard firmware,
  the Linux image, or both.

## 10. Desktop app analysis (AnkerMake Slicer 0.9.45_3, Windows)

Goal: find whether the official desktop app holds the key to decrypt the OTA package.
Fetched via `get_app_version` (hub app API v1, no auth/serial sent). Installer MD5
`5150f7709534c56b39d98bdf5790bc59`, verified. It is a **Qt/C++ NSIS installer, not Electron**
(so no readable JS/asar; logic is compiled). OpenSSL 1.1 (`libcrypto-1_1-x64.dll`).

`get_app_version` also returned the current app, **eufyMake / Anker Make Studio 5.1.3**
(`Anker_Make_Studio_OTA_V5.1.3.zip`, 356 MB Win / 499 MB Mac universal). Not analysed yet.

### Findings (from `plugins/anker_plugin_network.dll`)

- Firmware handling is **cloud-orchestration only**. The relevant symbols are
  `authDeviceUpdateFirmware`, `selectSystemFirmwareVersion` (MQTT/device commands) and PPPP
  `SOCKET_CMD_SELECT_FROM_UPDATE` / `SOCKET_CMD_AUTO_SELECT_FROM_UPDATE`. There is **no** local
  firmware push, no `.bin`/`.swu` upload, and no offline/USB/bootloader flashing path in the app.
- Asymmetric crypto in the Anker code is **EC/ECDH only** (`EVP_PKEY_derive`,
  `EVP_PKEY_get1_EC_KEY`, `EVP_PKEY_keygen`) — the same ECDH `libflagship` uses for login.
  **No RSA private-key decrypt** and **no embedded RSA private key** (a PEM scan of the whole app
  found only the `make-us` / `GD_CA` TLS certs).
- The per-package `secret_key` from the OTA response is **128 bytes = RSA-1024 ciphertext**.
  With no RSA key in the app, the app cannot unwrap it. **Conclusion: the printer decrypts its own
  firmware**; the RSA-1024 private key lives on the device, not in the desktop software.
- AES is present (`EVP_aes_256_cbc`, `QAESEncryption`, a literal `AES key: ` debug log) and is used
  for MQTT payloads and gcode, as `libflagship` already shows. A hardcoded 32-byte key
  `<sha256-redacted>` is embedded in the network
  plugin. **Tested against the firmware package (AES-256 CBC with IV `3DPrintAnkerMake`, zeros, and
  leading-16; and ECB) — none produce a ZIP/gzip/squashfs/ext header.** So it is not the
  firmware-package key; it is likely the gcode/asset key. `3DPrintAnkerMake` is the known Anker AES IV.

### Implication for installing custom firmware

The encrypted OTA package **cannot be opened or forged from the PC side** — it needs the printer's
on-device RSA key, and the stock update flow almost certainly verifies an Anker signature. So the
cloud/OTA route is not a usable path for custom firmware.

The realistic paths are **local hardware flashing of the STM32F407 mainboard**, independent of
Anker's OTA:
1. **SWD via ST-Link** on the board's debug header — the normal way to flash custom Marlin. May be
   blocked if the MCU has read-out protection (RDP) set; check `OPTR`/RDP level before assuming.
2. **STM32 ROM bootloader** (BOOT0 high + UART/DFU), if RDP allows it.
3. A **bootloader-based SD/USB `.bin` update**, if the stock bootloader accepts an unsigned image.
   `M3009` shows a custom bootloader at flash `0x08000000`, length up to `0xC000` (48 KB); its
   acceptance rules are unknown and need checking on the device.

All three need physical access and the printer idle. **Deferred: printer is mid-print (~11 h left as
of this session).** Do not attempt until it finishes, and dump the stock flash first if RDP permits.

## 11. Reassessment: two-board architecture and the Linux board

Confirmed that the M5 is two processors, and the **Linux board (in the touchscreen/camera module),
not the STM32, is what performs firmware updates.**

### Architecture (now well supported)

| Board | Chip | Role | Links |
|---|---|---|---|
| Base "V8111" mainboard | STM32F407 (GD32F407 variant) | Motion only (Marlin). Slave. | Factory/debug UART = **USART1 PA9/PA10 @1M**. Link to Linux = **USART3 PD8/PD9 @1M** (`SERIAL_PORT_2`). Nozzle = **UART4 @115200**. |
| Touchscreen/camera module | **Ingenic T40/T41-class XBurst (MIPS), dual-core ~1.2 GHz + XBurst0 240 MHz + AI accel** | Linux master: networking (MQTT/PPPP), camera + AI, touchscreen UI, **and the updater**. | Talks to STM32 over USART3. Mounts USB at `/tmp/udisk0`; AI models in `/usr/data/local/model/`. |

Evidence for the SoC: Notebookcheck's spec table ("Dual XBurst 1.2GHz + XBurst0 240MHz"); XBurst = Ingenic.
Evidence the Linux board updates: app strings `device is unzipping the file:`, `MB estimateUnzipTime:`,
`mqtt_package_handler`, and Linux paths baked into the app (`/tmp/udisk0`, `/usr/data/local/`).

### OTA flow (as understood)

1. App or schedule sends MQTT `0x3f3 ZZ_MQTT_CMD_ALLOW_FIRMWARE_UPDATE` (value unknown).
2. Linux board calls `ota_get_rom_version`, gets the S3 URL + 128-byte (RSA-1024) `secret_key`.
3. Board downloads the 58 MB package (fully AES-encrypted, entropy 8.0 end to end), unwraps the AES key
   with its **on-device RSA private key**, decrypts, unzips.
4. Package contains the Linux image (kernel/rootfs) **and** the STM32 Marlin binary; the board flashes
   the STM32 over USART3.

The cloud/OTA path is **closed for custom firmware**: the package is encrypted with a key only the
printer holds, and the updater almost certainly checks an Anker signature. Redirecting the OTA host
(DNS/hosts → your server, if TLS is not pinned to `make-us.crt`) would let you *study* the flow but not
*inject* a custom payload, unless the signature check turns out to be weak.

### How to explore / own the Linux board

Ranked. All hardware steps need the case open and the printer idle — **deferred: mid-print (~11 h)**.
Do a flash dump before writing anything, and identify the Ingenic USB recovery path first.

1. **UART serial console on the Ingenic board — primary route.** Find the 3-pin debug header
   (GND/TX/RX), attach a 3.3 V USB-TTL adapter (try 115200). Expect a U-Boot banner (which names the
   exact SoC, DRAM, and flash) and a Linux boot. Interrupt U-Boot for a prompt; from there dump flash,
   change `bootargs` (e.g. `init=/bin/sh`), or boot a custom kernel. This is the main path to a root
   shell and to understanding the system.
2. **Dump the flash first.** Identify the part (SPI-NAND / eMMC). Dump via U-Boot or a chip reader.
   The rootfs gives the RSA private key, the partition/updater layout, and a recovery baseline.
3. **Ingenic USB boot (boot ROM recovery).** Ingenic SoCs expose a USB recovery mode for low-level
   reflash; this is the nuke-and-pave route for replacing the OS and the unbrick path. Tooling:
   Ingenic `usbloader`/burn tools and community equivalents (see Ingenic T-series BSPs,
   thingino/OpenIPC toolchains).
4. **Software recon (when printer is idle, with your OK — it contacts the printer):**
   - MQTT via `ankerctl`: enumerate `0x40b DEVICE_LOG_UPLOAD`, `0x419 SYSTEM_CHECK`, `0x3ea
     FIRMWARE_VERSION`. Logs may reveal paths/versions and an on-device debug surface.
   - Network scan of the board's IP for telnet / SSH / ADB / http debug services.

### Replacing the OS — two realistic end states

- **Tier 1 (recommended): root + keep Anker's Linux, de-cloud it.** Get root via UART, add your own
  services (dropbear SSH; a Klipper/Moonraker bridge driving the STM32 over USART3 @1M; or
  ankerctl-style local control). Lowest risk, keeps the camera and touchscreen working. This is what
  most owners of these abandoned machines actually want.
- **Tier 2: full custom Linux for the Ingenic T40/T41.** Build U-Boot + kernel + buildroot from the
  Ingenic BSP (and lean on thingino/OpenIPC T-series work). Needs the exact SoC, DRAM timing, display
  panel, camera sensor and flash layout — all obtainable from the UART boot log + a flash dump. Large
  project; camera/AI and touchscreen bring-up are the hard parts.

### Non-invasive steps available now (printer printing)
- Acquire a 3.3 V USB-TTL serial adapter.
- Optional: pull Studio 5.1.3 and re-check (unlikely to change the printer-side-decryption conclusion).
- Plan the teardown; locate the Linux PCB and its debug header. Defer all printer contact until idle.
