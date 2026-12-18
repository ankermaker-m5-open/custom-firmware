# X2000 USB boot protocol and SPL mailbox

What the `emmc-loader/` scripts do on the wire.

## ROM commands (USB `a108:eaef`)

Vendor control transfers, `0x40` out / `0xC0` in, no data stage:
`wValue = param >> 16`, `wIndex = param & 0xffff`.

| Request | # | Meaning |
|---|---|---|
| `GET_CPU_INFO` | 0 (in, 8 B) | returns `X2000` |
| `SET_DATA_ADDRESS` | 1 | address for the next bulk transfer |
| `SET_DATA_LENGTH` | 2 | its length |
| `PROGRAM_START1` | 4 | jump to address |

Bulk endpoints: `0x01` out, `0x81` in. To run the SPL: set address `0xb2401000`,
set length, bulk out, then start at `0xb2401800`. Use pyusb; the stock `usbboot`
tool times out (`-7`) on some hosts.

The ROM does not service USB while the SPL is running. Several launches per
power-cycle work, as long as each one finishes or resets cleanly.

## SPL mailbox

| Address | Meaning |
|---|---|
| `0xb2401410` | status; `0x11110000` = running |
| `0xb2401414` | `0xDEADF00D` = skip DDR init on the next launch |
| `0xb2401418` | source address for a write |
| `0xb240141c` | `0x0DEAD0DE` = watchdog-reset after a good write |
| `0xb2401420` / `24` / `28` | stage / start LBA / block count |
| `0xb240142c` | `0xA54E4B52` = arm a write |
| `0xb2401430`, `0xb2401450` | `m[0..4]`, `j[0..4]` result words |

| Stage | Does | Limit |
|---|---|---|
| 1 | DDR init, return | |
| 12 | read eMMC to DRAM (`0xa0000000`) | 128 blocks when chained; 512 hung |
| 13 | write from TCM (`0xb2404000`) | **28 blocks.** The last 2 KiB of a 16 KiB buffer is unreliable |
| 14 | read eMMC to TCM | 24 blocks |
| 20 / 21 | read eMMC boot partition 1 / 2 | leaves the card switched; power-cycle after. Both are empty on this printer |
| 22 | watchdog reset | |

Success markers: read `m[4]=0x5A040001`, write `m[4]=0x5B040001`.

## eMMC bring-up facts

MSC0 at `0xb3450000`, pins PD16–PD25 function 0 (not PA16–25, which is the
X1000 map). Init clock `MSC0CDR=0xA020001D` (400 kHz), then `0xA0200001`
(~6 MHz). Between commands wait for the inhibit bits; do not reset the
controller. Use one CMD18 for the whole range: repeated CMD17 hangs at 32 blocks.
