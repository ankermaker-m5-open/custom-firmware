# M5 teardown and UART console procedure

> **Written before the board was opened. What we now know:** the SoC is an
> Ingenic **X2000** (not T40/T41), storage is eMMC, and the console runs at
> **3 Mbaud, 3.3 V, output only** (the RX pad gets no response). So UART is
> useful for watching boots, not for getting a shell. Root comes from the SPL
> flash in `REBUILD.md`. Use this file for the teardown steps.

Goal: get a serial console on the **Ingenic Linux board** (the touchscreen/camera module), capture a
boot log, and dump the flash — the groundwork for rooting or replacing the OS (see
`firmware-mods-overview.md` sections 10–11 for why this board is the target).

> **Do this only with the printer idle and fully powered off at the wall.** Finish the current print
> first. These steps assume you own the machine and accept the warranty/bricking risk. Dump the flash
> **before** writing anything, and read the Recovery section before you start.

Status of the facts here: the SoC is Ingenic T40/T41-class (from the published CPU spec), the STM32 UART
assignments are from the Marlin source, and the general Ingenic bring-up is standard. **The exact pad
locations, logic voltage, and console baud on your board are unknown and must be measured** — don't
trust a pinout you didn't verify.

---

## 1. Tools and materials

Essential:
- **USB-TTL serial adapter** with a **selectable 3.3 V / 1.8 V** logic level (e.g. CP2102, FT232 with a
  level setting, or an adapter with a VCCIO pin). Many Ingenic T40/T41 designs run the console at
  **1.8 V**, not 3.3 V — a fixed-3.3 V adapter can damage a 1.8 V pin. Get one you can set, or add a
  level shifter.
- **Multimeter** (continuity + DC volts).
- Fine jumper wires / test hooks / pogo pins; fine-tip soldering iron if the pads are unpopulated.
- Phillips + any security bits; plastic spudger/pry tools; trays and a phone for teardown photos.
- Anti-static: wrist strap or at least work on a grounded surface.

Strongly recommended:
- **Logic analyzer or oscilloscope** — the fastest way to find TX and measure the exact baud.
- A **USB flash drive** (the board auto-mounts one at `/tmp/udisk0`) to copy a flash dump off the board.

For flash-off (fallback): a programmer matching the flash type (CH341A for SPI-NOR — set to the right
voltage; an eMMC reader or in-system eMMC adapter for eMMC).

---

## 2. Teardown: reach the Linux PCB

The Linux PCB is a **separate board inside the touchscreen/camera module** (the head unit), not the
V8111 mainboard in the base. The spare-parts lists treat "Mainboard", "Linux PCB", "Display" and
"Camera" as distinct items.

1. Power off; unplug the mains cable. Leave it unplugged.
2. Work the head/touchscreen module: remove its back cover (screws usually under rubber feet, stickers,
   or the bezel). Photograph each layer and keep screws sorted — lengths differ.
3. Inside you should find the display, the camera module, and the **Linux PCB** carrying the large SoC
   (the biggest IC, often under an EMI can or with a heatsink/thermal pad) plus a RAM package and a
   flash chip.
4. Identify the three chips you care about:
   - **SoC**: largest BGA, likely silkscreened or laser-marked "Ingenic T40"/"T41" (or similar). Record
     the exact marking — it pins down the BSP you'll need.
   - **DRAM**: a package next to the SoC (may be package-on-package on top of the SoC).
   - **Flash**: either an 8-pin SOIC (SPI-NOR/NAND) or a BGA (eMMC/SPI-NAND). Record its markings too.

Leave ribbon cables connected if you can route a serial lead out without unplugging the display/camera —
you want it booting normally while you watch.

---

## 3. Find the UART pads (GND / TX / RX)

Look for a row of **3–4 pads or a small header** near the SoC, sometimes labeled (TX/RX/GND, or
UART0/U0). The order GND–TX–RX–VCC is common but **not guaranteed**. Identify each pad, don't assume:

- **GND**: continuity (beep) to a large ground pour, the EMI shield, a USB/metal shell, or the negative
  leg of a big electrolytic cap. Find this first; it's your reference.
- **VCC**: steady DC (1.8 V or 3.3 V) with the board powered. **Do not wire this to your adapter.**
- **TX (board → you)**: with the board powered on, this pin **idles at the logic voltage and shows
  bursts of activity during the first seconds of boot.** On a multimeter (DC volts) it reads near VCC at
  idle and flickers/drops during boot; on a scope/logic analyzer you'll see the serial bursts clearly.
- **RX (you → board)**: usually quiet — floating or a weak pull-up, little boot activity. It's the
  leftover pin once you've found GND, VCC, and TX.

**Measure the logic voltage** of the TX pad at idle (1.8 V vs 3.3 V) and set your adapter to match
before connecting anything.

If there are no obvious pads, the console UART may be on test points elsewhere, or multiplexed — a scope
sweep of candidate points during power-on, looking for the ~start-of-boot burst, is the reliable way.

---

## 4. Wire the adapter

Cross TX/RX, share ground, leave power alone:

```
Board GND  ── Adapter GND
Board TX   ── Adapter RX
Board RX   ── Adapter TX
Board VCC  ──  (leave unconnected)
Adapter VCCIO set to the measured board logic level (1.8 V or 3.3 V)
```

Double-check GND before powering on. A reversed TX/RX just shows nothing (safe to swap and retry); VCC
miswiring or a level mismatch can damage the pin.

---

## 5. Serial terminal and capture the boot log

On Linux the adapter appears as `/dev/ttyUSB0` (or `/dev/ttyACM0`). Capture everything to a file.

```sh
# picocom (nice for logging). 8N1, no flow control.
picocom -b 115200 -f n -l --logfile m5-boot.log /dev/ttyUSB0
# alternatives:
# screen /dev/ttyUSB0 115200
# minicom -D /dev/ttyUSB0 -b 115200   (turn hardware/software flow control OFF)
```

**Baud**: try **115200** first (most common for Ingenic), then 57600. If you have a logic analyzer,
measure the narrowest pulse on TX — baud ≈ 1 / (narrowest bit width). Garbage/gibberish on screen
usually means wrong baud (or wrong logic level).

Power on the board and record the full log. Pull these out of it:

- **SoC and clocks** — the exact Ingenic part and core speeds.
- **DRAM init** — size and timing (needed for Tier-2 OS replacement).
- **U-Boot version and banner**, and the **autoboot countdown** ("Hit any key to stop autoboot").
- **Flash type and partition map** — lines like "Creating N MTD partitions" / `mtdparts`, or eMMC
  partition info. This is the layout you'll dump and later modify.
- **`bootargs` / `bootcmd`** (you'll read these fully from U-Boot in the next step).
- **Kernel version**, rootfs type (squashfs/ubifs/ext4), and the **login prompt** (which getty/service).

Send me `m5-boot.log` and I'll map the partitions, SoC, and boot chain for you.

---

## 6. Get to a prompt

Two layers can give you control:

**U-Boot (preferred).** During the autoboot countdown, press a key (often any key; sometimes a specific
one). At the `=>` / `u-boot#` prompt:

```
printenv                  # full bootargs/bootcmd, flash offsets, board config
help                      # available commands (sf/nand/mmc/md/mw/tftp/fatload/ext4load...)
```

To get a root shell on the stock rootfs, append a single-user init to the kernel args, then boot. The
exact variable is in `printenv` (commonly `bootargs`); add **one** of:

```
init=/bin/sh        # or:  single      (then re-save/boot per this board's bootcmd)
```

Change it in RAM and boot once (don't permanently overwrite env until you've dumped flash). Example
shape (adapt to the real variable names you see):

```
setenv bootargs ${bootargs} init=/bin/sh
boot
```

**Linux login.** If U-Boot autoboot is locked and you land at a login prompt with no known credentials,
don't guess indefinitely — go dump the flash (next section) and recover `/etc/passwd`+`/etc/shadow`
offline, or use the `init=/bin/sh` route if you can reach U-Boot at all.

Note what you find: is U-Boot interruptible? Is there a login prompt? Any password? That determines the
next move.

---

## 7. Dump the flash (do this before writing anything)

The dump is your recovery baseline **and** the source for the RSA key, partition layout, and updater
logic.

**From a root shell (easiest if you got one):**
```sh
cat /proc/mtd                      # list partitions (mtd0, mtd1, ...)
mount | grep udisk                 # confirm your USB stick at /tmp/udisk0
# SPI-NAND/NOR partitions:
for i in $(seq 0 7); do [ -e /dev/mtd$i ] && dd if=/dev/mtd$i of=/tmp/udisk0/mtd$i.bin; done
# or, for NAND with OOB, if nanddump exists:
# nanddump -f /tmp/udisk0/mtd$i.nand /dev/mtd$i
# eMMC instead of MTD:
ls /dev/mmcblk*; dd if=/dev/mmcblk0 of=/tmp/udisk0/emmc-full.bin bs=4M   # large; or per-partition
sync
```

**From U-Boot (if no shell):** probe the flash and read it into RAM, then save to USB/SD or send over
serial. Commands depend on flash type (`sf probe` + `sf read` for SPI-NOR; `nand read` for NAND; `mmc`
for eMMC) and offsets from `printenv`. Saving over serial (ymodem/`loady`) is slow but works.

**Chip-off (fallback):** read the flash with a programmer matching its type and voltage. Mind that many
Ingenic designs use **1.8 V** SPI-NAND — a 3.3 V-only CH341A can corrupt or damage it; use a 1.8 V-capable
reader/adapter.

Keep the raw dump(s) safe and untouched. Send them over (or just `/proc/mtd`, `printenv`, and the boot
log) and I'll work out the partition map and extraction.

---

## 8. Recovery / unbrick (know this before you start)

- **Keep the untouched flash dump** — it's your restore image.
- **Ingenic USB boot (boot ROM).** Ingenic SoCs expose a USB recovery mode: with the flash
  unbootable/erased, or a boot-select pin/key held at power-on, the SoC enumerates as an Ingenic USB
  device and accepts a first-stage loader over USB, from which you can reflash. The exact trigger
  (a pad to pull, a held key) is board-specific — look for it in the U-Boot source/boot log or on the
  silk. Confirm you can enter this mode **before** you overwrite anything.
- Don't permanently rewrite U-Boot env or any partition until you have both the dump and a working
  recovery path verified.

---

## 9. Secondary: the STM32 base board

Independent of the Linux board, the STM32F407 "V8111" mainboard has its own serial:

- **USART1 = PA9/PA10**, the factory/debug header. In the stock firmware this is Marlin's host serial.
  **Baud is 1,000,000** (nonstandard) — your adapter must support 1 Mbaud. You can watch `echo:`/
  `TempErrorCode:` output and send G-code here.
- **USART3 = PD8/PD9** is the board-to-board link to the Linux side (also 1 Mbaud) — useful to sniff the
  Marlin↔Linux protocol with a passive tap, but not a console.
- To reflash the STM32 itself: its SWD header (ST-Link) or the STM32 ROM bootloader (BOOT0 + USART1).
  Check for read-out protection (RDP) first. This only replaces motion firmware; it does not touch the
  Linux board.

---

## 10. What to send back for analysis

When the print is done and you've done the above, the useful artifacts are:
1. `m5-boot.log` (full power-on capture).
2. U-Boot `printenv` output and `help`.
3. `cat /proc/mtd` (or eMMC partition list) and `uname -a` if you get a shell.
4. The flash dump(s).

With those I can map the partitions, locate the RSA key and updater, and lay out the exact path to
either Tier-1 (root + de-cloud, keep Anker's OS) or Tier-2 (full custom Linux).
