# Captures

Raw evidence behind the docs. Checked for device identifiers before adding.

| File (`marlin/`) | What it is |
|---|---|
| `m503.txt` | Full `M503` settings dump, firmware v3.1.25 |
| `mcode_probe_results.txt`, `mcode_probe_followup.txt` | Read probes of the M3xxx range. **Includes one `M3003 V0` write**, sent before we knew it was the nozzle probe threshold. Anker's app restored 334 about four minutes later, before any homing |
| `mcode_motion_probe.txt`, `mcode_z_probe.txt`, `mcode_z_probe_v2.txt` | M2022–M2025 sensorless probes |
| `probe_g28_only.txt`, `probe_z_final.txt` | Full G28 homing traces |

Larger captures stay outside this repo: see `../captures-manifest.md`.
