# M5 Marlin port

Upstream Marlin's latest release, changed so that it does what the M5's
stock motion-board firmware does: the same output on the serial line to the
Linux board, the same safety behaviour, and the full feature set. This
folder is the guide and the means to reproduce it. The goal, the wire
contract and the backout plan are in
`../firmware/docs/marlin/replacement-firmware.md`.

## Sources

| What | Where |
|---|---|
| Target | Marlin **2.1.3** (latest release), `codeload.github.com/MarlinFirmware/Marlin/tar.gz/2.1.3` |
| Anker's base | upstream `bugfix-2.0.x` at `2e9f819d5` (2021-09-12) |
| Anker's GPL source (v3.0.75) | `../firmware/reference/firmware-images/anker-gpl-marlin-patches/` applied to that base |
| What the printer runs (v3.1.25) | Its live replies, reproduced by `../firmware/tests/fakes/marlin_sim*.go` |

Where Anker's published source (v3.0.75) and the printer (v3.1.25) differ,
**the printer wins**: the port matches the simulator, which was built from
live captures.

## Layout

| Path | Contents |
|---|---|
| `config/m5-settings.txt` | Every M5 setting, with its source; applied to 2.1.3's Configuration files |
| `config/m5-native.txt` | Overlay for the host test build (simulated board instead of M5 hardware) |
| `config/renames.txt` | Marlin 2.0 to 2.1 setting names |
| `patches/m5-port.patch` | The port's source changes against 2.1.3 |
| `inventory.md` | Every change Anker made, what it does, and what the port does with it |
| `re/notes.md` | What the stock V3.1.25 binary does where Anker's source is older |
| `re/xref.py` | Finds code that loads a string (literal-pool builds) |
| `scripts/setup.sh` | Downloads 2.1.3 into `work/` (ignored by git) and builds `work/m5` from the patch and settings |
| `scripts/export.sh` | Writes `work/m5`'s changes back to `patches/m5-port.patch` |
| `scripts/native.sh` | Builds the host test firmware into `work/m5-native` |
| `scripts/package.sh` | Makes the flashable file: stock boot2 (`0x34000` bytes) + the app linked at `0x08040000` |
| `tests/` | Host tests of hardware-free parts (`tests/run.sh`): the nozzle board protocol and the temperature safety layer, which replays the printer's logged lines (`../firmware/reference/captures/marlin/temp_watch_lines.txt`, made by `tests/fixtures/extract_stock_traces.py`) |
| `scripts/apply_config.py` | Applies a settings list; refuses unknown or ambiguous names |
| `scripts/full_config_macros.sh`, `compare_config.py` | Resolve a tree's configuration and compare two of them |

## Testing

The wire behaviour is tested by `../firmware/tests/conformance`: the same
scenarios run against the simulator (which matches the printer's captures)
and against the host build of this port.

```sh
scripts/native.sh                       # prints the program path
cd ../firmware
M5_NATIVE_FIRMWARE=<that path> go test ./tests/conformance/
```

The printer build (`work/m5/.pio/build/ANKER_M5/marlin_firmware.bin`):

```sh
cd work/m5 && ../.venv/bin/pio run -e ANKER_M5
```

It is not safe to flash until `inventory.md` §5 items 0-5 are done.
`scripts/package.sh` then writes `work/out/marlin_firmware.bin`.

Host tests (in the `m5dev` container): `tests/run.sh`.

## Rules the port follows

1. **The printer's behaviour is the spec.** Every reply the simulator
   produces, the port produces, byte for byte, except the deliberate fixes
   listed in `replacement-firmware.md`.
2. **Hardware values come from the printer**: the `M503` dump
   (`../firmware/reference/captures/marlin/m503.txt`) first, then Anker's
   configuration. Upstream defaults are never left in place for a value
   the M5 sets.
3. **Safety is never reduced.** Thermal protection periods and limits are
   the same or tighter. Anker's thermistor tables, heater cut-off and
   nozzle-board fault handling are carried over unchanged.
4. **Every Anker change is accounted for** in `inventory.md`: ported,
   already in upstream, or not needed (with the reason).
5. **Each patch is checked** by building and by the conformance tests
   against the simulator's expectations.
