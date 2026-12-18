# Marlin features we MUST preserve

If any of these stop working, the printer is less useful than
shipped. The agent must call the right commands in the right order
and expose UI/API for anything the user controls.

## Must-have (parity with factory)

| Feature | How Marlin does it | Anker extension? |
|---|---|---|
| Hotend + bed heat + PID | M104/M109/M140/M190, M301/M304 | no |
| Auto temp report | M155 S3                       | no |
| Hotend selection (profile) | **M3035 H\<n\>**          | **yes** |
| Fan control            | M106/M107                     | no |
| Homing (XYZ)           | G28                           | no |
| Auto bed leveling      | G29 (multi-point + nozzle-as-probe + averaging) | heavy custom |
| Enable mesh            | M420 S1                       | no |
| Set mesh point         | M421                          | no |
| Z-probe offset         | M851 (+ **M3032 P**)          | yes (custom range) |
| Nozzle temp profile    | **M3035 H\<n\>**              | yes |
| Bed-leveling temp      | **M3033 S\<60..250\>**        | yes |
| Babystep               | M290 Z\<f\>                   | no |
| Linear Advance         | M900 K / M900 A               | no |
| TMC driver config      | M569/M906/M913/M914           | no (just standard Marlin flag set) |
| Firmware retraction    | M209                          | no |
| Motion limits          | M201/M203/M204/M205           | no |
| Position query         | M114                          | no |
| Emergency stop         | M112                          | no |
| Clogged-nozzle detection | **M3034 [C/S/T]**           | yes |
| Nozzle MCU gateway     | **M3011 S\<n\>**              | yes |
| Nozzle probe threshold | **M3003** (read); `V\<n\>` only to restore | yes |

## Important to preserve (strongly expected)

- Power-on splash + startup beep: the stock firmware beeps at boot via
  `pwm_buzzer.ko`. Not a Marlin feature per se — agent UI job.
- G-code checksum verification (`Nxxx *CRC`). Anker's `@` prefix is
  the Marlin wrapper; CRC is standard Marlin. Our G-code sender
  module must compute + attach it, and handle RESEND requests.

## Nice-to-have (Anker ships these; we may preserve)

- Filament-runout alarm (Linux-side `material_detect.ko`) wired to a touchscreen prompt.
- Auto power-off after print complete (if set).
- Print-time estimator (slicer or agent-side — not Marlin).

## Not preserving

- Anker's proprietary cloud slicing hooks (`start_cloud_slice`,
  `get_cloud_slice_progress`). Slicing happens in the user's slicer.
- Anker's P2P "remote view" through their relay — replaced by VPN.
- Factory-test mode (`factory_test_5x` binary) — dev-time only, not
  user-facing.
