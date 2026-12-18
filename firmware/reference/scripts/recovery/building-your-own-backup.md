# Building your own recovery blobs

End-to-end walk-through for capturing recovery images from **your own
AnkerMake M5** — the printer-specific "birth certificate" you'll want
in hand before any modification.

## Why you can't use someone else's backup

Several things on each M5 are device-unique:

- **RSA keys** (`upgrade.key`, `marlin.key`) baked into the `config`
  partition at manufacture — each printer has its own keypair.
- **MQTT credentials** (`AesKey`, `MqttClientId`, derived from SN +
  MAC) in `nvs_app`.
- **Serial number, DUID, WiFi MAC** stored in `nvs_app`.
- **Bootloader + SPL** are identical across printers of the same
  hardware revision, but there's no public source — you need to
  capture yours before you can replace yours.

Our test printer's blobs live in
`$M5_RESEARCH/unmodified-backup/` (see
`reference/captures-manifest.md`). Copying those onto another device
would wipe its identity and brick its ability to talk to Anker's
cloud (not that we care about Anker, but you'd also lose decryption
of OTA bundles signed to your old SN and the MQTT re-identification).

**Capture from your own printer, every time.**

---

## Prerequisites

### Hardware

- An AnkerMake M5 (at any stock firmware level — procedure doesn't
  care).
- A **Linux host** for talking to the printer's ROM. A Raspberry Pi
  3B works; our research used one at `<ADMIN_HOST_IP>`. Any Linux
  machine with USB-A will do. (macOS has trouble with the Ingenic
  ROM's quirky USB enumeration; stick with Linux.)
- **USB-A → USB-C cable.** This plugs into the TOP of the printer
  head (labeled USB-C on the touchscreen module). This port is
  normally unused — it's the diagnostic path.
- The printer's **base umbilical** must stay plugged in. The top
  USB-C does **not** power the Linux PCB; power must come from the
  base. USB-only = dead board.

### Soldering (optional — see "Hold vs. solder" below)

If you'll only ever recover once, you can hold a pair of tweezers on
the BOOT pads at power-on and skip soldering entirely. If you want a
re-usable recovery path (strongly recommended — recovery often needs
multiple attempts), solder a short wire pigtail. Need:

- Fine-tip soldering iron (0.4 mm or smaller).
- Thin wire — 30 AWG wire-wrap or similar. A 5 cm length is enough.
- Flux pen.
- Optional: a 2-pin JST or a tactile switch soldered inline with the
  wire — turns the recovery short into a button press.

### Software on the Linux host

```bash
sudo apt install build-essential libusb-1.0-0-dev git python3-usb
```

- `ingenic-usbboot` (ballaswag fork): clone + build
  ```bash
  git clone https://github.com/ballaswag/ingenic-usbboot.git
  cd ingenic-usbboot && make
  ```
- `u-boot-2014.04` source + a MIPS cross-toolchain, if you'll be
  rebuilding the SPL. See the "SPL build recipe" at the end.
- Our Python scripts from `../emmc-loader/`. Copy them to a
  convenient location (e.g. `~/m5/`).

---

## Step 1 — Open the printer

Follow `../../teardown-and-uart.md` to reach the **Linux PCB** inside
the touchscreen/camera module. That doc is primarily about the UART
console — for this procedure you only need to see the top-side of the
Linux PCB. Skip the UART-pads section; you'll just need:

- The Linux PCB exposed with its connectors still plugged.
- Clear line of sight to the bottom edge of the board where two
  unpopulated tactile-switch footprints sit next to a red JST
  connector.

**Keep the display + camera ribbons connected.** The board boots
fine without them, but reconnecting ribbon cables repeatedly is a
good way to damage them.

---

## Step 2 — Find the BOOT pad

On the **bottom edge of the Linux PCB, next to the red JST
connector**, there are **two unpopulated tactile switches**:

```
    bottom edge of Linux PCB
    ────┬─────────────────────┬────
        │  ┌─────┐   ┌─────┐  │
        │  │ RST │   │BOOT │  │
        │  └─────┘   └─────┘  │
        │  (silkscreen + 2    │
        │   or 3 land-pads    │
        │   per footprint —   │
        │   no switches)      │
    ────┴─────────────────────┴────
         red JST connector here
```

Silkscreen reads `REST` (sic) and `BOOT`. Both footprints are **bare
pads** — no actual switches mounted.

### The 1+2 vs. 1+3 rule — critical

The **BOOT** footprint has **3 lands**. Only the correct short works:

| Lands shorted | What happens | Want this? |
|---|---|---|
| **1 + 2** (adjacent, one side) | **ROM enters USB download mode. Clean enumeration.** | ✅ YES |
| 1 + 3 (outer, both ends)      | ROM comes up BROKEN — enumerates then fails every control transfer with `-32` / `-71` / `-110` on any host. **Known-bad; cost a lot of time to debug.** | 🔴 NO |
| All 3 shorted                 | Normal boot, printer beeps + tries to run Linux | 🔴 NO |
| None                           | Normal boot | 🔴 NO |

**Visual identification:** the three lands aren't in a line — look
closely. Two of them are side-by-side on one half of the footprint
(these are "1" and "2") and the third is isolated on the other half
("3"). You want to bridge the **adjacent pair**.

Our research session spent weeks on `-32` enumeration failures that
turned out to be "we were shorting 1+3." Don't repeat that; verify
you have the adjacent pair before soldering.

---

## Step 3 — Hold vs. solder

### Option A — Hold with tweezers (zero soldering, one-shot)

If you'll use the recovery path once and then forget it exists:

1. Grab fine tweezers; set them aside.
2. Perform the capture sequence in Step 4 — holding the tweezers
   across lands 1+2 **before** reconnecting the base power cable.
3. Keep the short held through power-on and for ~5 seconds after.
4. Release.

Risk: slipping onto lands 3 (mid-capture) kicks you into a
`-32`-fail state; you'll have to power-cycle and retry.

### Option B — Solder a permanent bridge (recommended)

**Observed behavior on this board:** 1+2 permanently bridged is
compatible with normal Linux boot. A cold power-on boots Linux as
usual; the ROM only diverts to USB download mode on specific reset
paths (WDT-triggered resets during the flash sequence, specifically).
Our whole modification + rewrite flow was done on a printer with
1+2 soldered permanently — zero intervention to boot normally the
rest of the time.

1. Tin lands 1 and 2 very lightly.
2. Solder a short jumper wire (~3 cm) connecting them directly.
3. Power on normally — Linux boots as before.
4. When you need USB-download mode, follow Step 4 — the ROM honors
   the bridge **at the reset vector it checks**, which the flasher
   triggers via WDT between chunks. The bridge enables unattended
   multi-hour flashes because every WDT reset re-enters download
   mode automatically.

### Option C — Pigtail + switch (if you want it switchable anyway)

Prefer being able to disable the bridge without un-soldering?
Terminate the two wires at a tactile switch or 2-pin header. Same
recovery capability; one extra component to install.

**Note on the reassembly doc:** the copy of `reassembly.md` in this
reference tree has a "must come off before reassembly" checklist
item for the BOOT bridge. That instruction is stale / overcautious
for a 1+2 bridge specifically — the behavior described above is
what's observed in practice. A 1+3 short IS fatal to boot (see
Step 2's table).

### Ground reference

The BOOT short is a signal-level switch (pulls BOOT select line to
GND through a weak pull-up). Lands 1 and 2 are NOT direct ground +
rail — they're the two sides of an open switch. So shorting them is
functionally identical to pressing the missing tactile button.

### Recommendation

**Option B** (permanent 1+2 bridge). Lets you recover whenever you
need, and the printer boots Linux normally the rest of the time.

---

## Step 4 — Enter USB download mode

With your BOOT bridge in place (or tweezers ready):

1. **Printer powered OFF.** Unplug the base umbilical.
2. **Wait for the fans to fully stop spinning.** This is important
   — if you repower while fans are still spinning, residual power
   on the Linux PCB means the SoC never hit a clean reset state,
   and the next boot comes up with **borked USB enumeration** (same
   symptom as the 1+3 wrong-pads case: enumerates then fails
   control transfers with `-32` / `-71` / `-110`). Watch the fans;
   once they're stopped, count ~2 more seconds. THEN continue.
3. **Connect USB-C to the top of the head module.** Other end to
   your Linux host.
4. **Hold the BOOT short active** (nothing to do if you soldered
   permanently; otherwise press your button / hold tweezers now).
5. **Plug in the base umbilical** to power on the printer.
6. Keep the BOOT short active for ~5 seconds after power-on.
7. Release.

### Verify

On the Linux host:

```bash
lsusb | grep Ingenic
# Expected: Bus 00X Device YYY: ID a108:eaef Ingenic Semiconductor Co., Ltd Boot Device
```

If you see `a108:eaef`, you're in USB download mode. The display
will stay **blank** — this is normal; the Ingenic ROM doesn't
initialize the LCD.

If you see enumerate-then-fail (`dmesg` shows `-32` or `-71` on the
control transfer), you probably shorted 1+3 or all 3. Power off,
inspect, retry.

If you see nothing at all, the ROM didn't enter download mode. Most
common causes:
- USB-C plugged in **after** power-on (hotplug doesn't work — ROM
  gates USB on VBUS at reset).
- Power coming only from USB — the Linux PCB needs base-umbilical
  power.
- BOOT short not actually making contact.

---

## Step 5 — Deploy the SPL

The ROM alone can only read/write DRAM. To touch the eMMC, we need
to upload our patched SPL (which knows how to init the Samsung eMMC
on this board).

**You need a working SPL binary.** Options:

- **Use ours** — build from `../emmc-loader/patch66.py` applied to
  u-boot-2014.04 (recipe below). The SPL is tiny (~8 KB) and has no
  per-device state; our build works on any M5 with the same Linux
  PCB revision.
- **Build your own** — see "SPL build recipe" at the bottom of this
  doc. Takes ~15 minutes if you have the toolchain ready.

Stage it where our Python scripts expect it:

```bash
cp u-boot-spl.bin ~/tools/ingenic-usbboot/spl.bin
```

The scripts in `../emmc-loader/` look for `~/tools/ingenic-usbboot/spl.bin`
by default.

---

## Step 6 — Capture your eMMC regions

Each capture = one power-cycle (one SPL launch per reset — ROM
constraint). The SPL **auto-resets via WDT after each read** when
BOOT is permanently bridged, so you can leave a loop running.

### 6a — Pre-GPT (SPL + u-boot + GPT, 1 MiB)

```bash
python3 ~/m5/pyread.py 0 2048 pre_gpt.bin
```

That's your bootloader + partition table. Needed if the pre-GPT ever
gets corrupted. **Device-specific**: GPT includes partition UUIDs
that are unique to your eMMC.

### 6b — OTA pointer partition (1 MiB)

```bash
python3 ~/m5/pyread.py --part ota ota_pointer.bin
```

The literal content is a short ASCII string: `ota:kernel\n` or
`ota:kernel2\n` depending on which slot is currently booting. This
is what you'll want to write when "reverting" between slots.

### 6c — Active kernel slot (p3, 8 MiB)

```bash
python3 ~/m5/pyread.py 149504 16384 pristine_kernel.img
```

(LBA 149504 = 8 MiB offset; 16384 blocks × 512 B = 8 MiB. Your kernel
slot sizes may differ by firmware version; cross-check with
`pre_gpt.bin`'s GPT after you've captured it.)

### 6d — Active rootfs slot (p4, 64 MiB)

```bash
python3 ~/m5/pyread.py 165888 131072 pristine_rootfs.img
```

Takes ~20 power-cycles at ~5.5 MiB per cycle (DRAM window limit),
unattended with BOOT permanently bridged. Plan a couple of hours.

### 6e — Config partition (8 MiB) — DEVICE KEYS LIVE HERE

```bash
python3 ~/m5/pyread.py --part config config.img
```

This is the one you can't skip. `config.img` holds:

- `upgrade.key` (RSA-1024 private) at offset `0x680800`
- `upgrade.pub` at `0x680400`
- Two more RSA private keys (marlin.key / tmp.key) at `0x180400` and
  `0x180800`
- Plaintext `AesKey=` for MQTT, `MqttClientId=`, your SN/DUID/MAC

Extract the keys:

```bash
# Rough extraction — adjust offsets if your firmware version shifted them.
# Each PEM is ~1700 bytes; look for '-----BEGIN RSA PRIVATE KEY-----'
dd if=config.img bs=1 skip=$((0x680800)) count=1740 of=upgrade.key
# ...or grep for PEM boundaries and slice precisely:
python3 - <<'PY'
import re
data = open("config.img", "rb").read()
for i, m in enumerate(re.finditer(rb'-----BEGIN RSA (PRIVATE|PUBLIC) KEY-----.+?-----END RSA (PRIVATE|PUBLIC) KEY-----', data, re.DOTALL)):
    kind = m.group(1).decode().lower()
    open(f'key_{i}_{kind}.pem', 'wb').write(m.group(0))
    print(f"found {kind} at offset 0x{m.start():x}, {m.end()-m.start()} bytes")
PY
```

Verify each PEM:

```bash
for f in key_*.pem; do openssl rsa -check -in "$f" -noout && echo "$f OK"; done
```

**Store these keys somewhere private. Never commit. Never share.**

Also pull your identity values as plaintext from `config.img`:

```bash
strings -n 10 config.img | grep -E '^(AesKey|MqttClientId|MqttPwd|Sn|DUID|Domain|MqttBroker)='
```

Copy those to a private, device-specific notes file alongside your
`.pem` keys.

### 6f — Backup JEDEC boot partitions (optional, usually zero)

Anker doesn't use the JEDEC boot partitions on this eMMC, but it
doesn't hurt to confirm:

```bash
python3 ~/m5/pyread_boot.py 1 8192 boot1.bin
python3 ~/m5/pyread_boot.py 2 8192 boot2.bin
```

If both files are all zeros, Anker isn't using them (expected).

---

## Step 7 — Run `populate-secrets.sh` to extract env vars

Now that you've captured `config.img` + the pristine blobs, run
the populate script to extract RSA PEMs, plaintext identity, and
per-file sha256s into an env file that all other scripts read:

```bash
cd $REPO/reference/scripts
./populate-secrets.sh \
    --config-img  ~/m5-backup/config.img \
    --backup-dir  ~/m5-backup
source ~/.m5-env
```

This produces:

| File | Mode | Contents |
|---|---|---|
| `~/.m5-env`                    | 0600 | Exports for `M5_PRINTER_SN`, `M5_PRINTER_DUID`, `M5_PRINTER_MAC`, `M5_AES_KEY_HEX`, paths to your keys + pristine blobs, and expected sha256s. **Source this file before running any recovery / flash / decrypt script.** |
| `~/.m5-secrets/upgrade.key`    | 0600 | Your device's RSA-1024 private key, used to decrypt OTA session keys. Extracted from `config.img`. |
| `~/.m5-secrets/upgrade.pub`    | 0600 | The matching public key. |
| `~/.m5-secrets/rsa_*_at_0x*.pem` | 0600 | All other PEM blocks the script found inside `config.img`, named by offset. See `.pem_inventory` for the catalog. |
| `~/.m5-secrets/config.img`     | 0600 | Copy of your config.img; used by the backend's `device_keys/<SN>/` provisioning. |

**All of this stays on your machine.** Don't commit, don't share,
don't paste into prompts. See `../secrets-env.md` for the full
operational flow.

## Step 8 — Build your `m5-backup/` directory

Lay out a directory with the shape matching `revert_to_factory.sh`'s
expectations:

```
my-m5-backup/
├── README.md                   ← describe which printer, when captured
├── pre_gpt.bin                 ← from 6a
├── pristine_ota_pointer.bin    ← from 6b (literal ota:kernel2\n padded to 1 MiB)
├── pristine_kernel.img         ← from 6c (current active kernel)
├── pristine_rootfs.img         ← from 6d (current active rootfs)
├── config.img                  ← from 6e — PRIVATE, do not share
├── keys/                       ← PRIVATE, do not share
│   ├── upgrade.key
│   ├── upgrade.pub
│   └── (other RSA keys)
├── identity.txt                ← SN/DUID/MAC/AesKey plaintext; PRIVATE
├── SHA256SUMS                  ← integrity sums
└── revert_to_factory.sh        ← adapted from
                                   `reference/scripts/recovery/revert_to_factory.sh`
                                   to point at your paths + correct LBAs
```

Generate `SHA256SUMS`:

```bash
cd my-m5-backup
sha256sum pre_gpt.bin pristine_*.img config.img > SHA256SUMS
sha256sum -c SHA256SUMS                           # confirm all OK
```

Adapt `revert_to_factory.sh`: open the version in
`reference/scripts/recovery/revert_to_factory.sh`, copy it to your
backup dir, and update the paths + any LBA values that changed
between firmware versions (verify from your `pre_gpt.bin`'s GPT —
`python3 -c 'import sys; print(open(sys.argv[1],"rb").read()[0x200:0x800].hex())' pre_gpt.bin | less` or
use `gdisk -l`-equivalent on a Linux host that supports it).

---

## Step 9 — Verify end-to-end before you trust it

Before you make ANY other modification:

1. Boot the printer normally (release the BOOT short if it's
   mechanical; leave soldered 1+2 — still boots fine).
2. Confirm the printer runs stock software (adb to it, run `cat
   /etc/version` or similar).
3. Verify your capture matches what's on-device by pulling the same
   bytes a second way (via `adb shell dd if=/dev/mmcblk0p<N>
   of=/tmp/foo bs=512 count=XXXX`, then `adb pull`, then
   `sha256sum`). If the two match, your SPL read is correct and your
   backup is trustworthy.

Only once verified: proceed with any modification you had planned.

---

## Step 10 — Reassemble

Follow `../../reassembly.md` to put the head module back together.

Keep the BOOT bridge in place — 1+2 permanently soldered is
compatible with normal Linux boot on this board (see Option B
above). The reassembly doc's "remove BOOT bridge" checklist item
is stale and can be ignored for a 1+2 bridge.

Only remove the bridge if you used **tweezers** (Option A — no
solder to remove) and don't want to leave a wire in the case. Even
then, you'll have to resolder before any future recovery, so weigh
the convenience.

---

## Alternative: the faster `adb+dd` path

If your printer **already has adb root** (stock Anker firmware does
**not**; you get it from the Phase 1 rootfs flash), you can skip the
BOOT pad entirely:

```bash
# On your admin workstation
adb root
adb shell 'dd if=/dev/mmcblk0 bs=1M count=1 of=/tmp/pre_gpt.bin'
adb pull /tmp/pre_gpt.bin ./
# And so on for each partition
```

This is the same data; it's just faster and doesn't require opening
the printer. The SPL/BOOT-pad route is the fallback for when the
printer won't boot Linux at all.

See `../capture/adb_full_backup.sh` for a pre-written script that
does the full backup via adb.

**If you're starting from scratch** on stock firmware, adb is disabled,
so the BOOT-pad route is the only way in. Use adb+dd for every backup
after that.

---

## SPL build recipe (if you need to build your own)

The patched SPL in `../emmc-loader/patch66.py` is a Python script
that modifies u-boot's SPL source. Full recipe:

```bash
# 1. Toolchain (MIPS LITTLE-endian — gcc-mipsel, NOT gcc-mips)
sudo apt install gcc-mipsel-linux-gnu

# 2. Clone u-boot 2014.04 (Ingenic's BSP target)
cd ~/tools
git clone https://github.com/tobunto/u-boot-2014.04.git
cd u-boot-2014.04

# 3. Fixes needed for gcc-14+ compatibility (see memory
#    usb-download-mode-confirmed.md for the full list):
#    - cp include/linux/compiler-gcc5.h include/linux/compiler-gcc14.h
#    - fetch spl/Makefile from upstream v2014.04
#    - force LDSCRIPT in spl/Makefile
#    - add -mno-abicalls to arch/mips/config.mk SPL branch
cp include/linux/compiler-gcc5.h include/linux/compiler-gcc14.h
# ... (see the memory for the full patch set; too long to inline here)

# 4. Apply our patch66 to common/spl/spl_jzsdhci.c
python3 ~/path/to/reference/scripts/emmc-loader/patch66.py \
    common/spl/spl_jzsdhci.c

# 5. Config + build
make halley5_uImage_msc2_config
export CROSS_COMPILE=mipsel-linux-gnu-
make -j1 spl/u-boot-spl.bin

# 6. Deploy
cp spl/u-boot-spl.bin ~/tools/ingenic-usbboot/spl.bin
```

Expected output: `~/tools/ingenic-usbboot/spl.bin` of **8308 bytes**.

The SPL is NOT device-specific — DDR params for the W63AH6NKB chip
on this board are compiled in via `ginfo`, and the chip is the same
across M5 units. You can share an SPL between units of the same
hardware revision without worry.

---

## Common gotchas

| Symptom | Cause |
|---|---|
| USB enumerates then fails with `-32` on every control transfer | Either (a) shorted lands 1+3 instead of 1+2, OR (b) re-powered before fans fully stopped — residual-power reset state borks enumeration. Unplug, wait for fans to stop + ~2s more, retry. |
| Printer beeps + boots normally | Shorted all 3 lands, or BOOT short not making contact. |
| USB doesn't enumerate at all | USB cable plugged in AFTER power-on (hotplug doesn't work), or printer powered via USB only (needs base umbilical), or BOOT short not actually conducting. |
| SPL loads but `pyread` hangs | Device went stale (~2 s after enumeration without activity). Script has to be running BEFORE power-on, waiting on the USB re-enum. See `pyloop.sh`. |
| 32-block hang on reads | `patch66.py` not applied (you're using an older SPL). CMD17 per-block has an unexplained wedge at 32 blocks; CMD18 at 6 MHz (patch66) sidesteps it. |

---

## What you should end up with

A directory on YOUR OWN machine (not in any `custom-*` project)
containing:

- `pre_gpt.bin` — your bootloader + GPT
- `pristine_ota_pointer.bin` — knows which slot is "pristine"
- `pristine_kernel.img` + `pristine_rootfs.img` — your active slot
- `config.img` — **private** — has your keys + identity
- `keys/*.pem` — **private** — your device's RSA keypairs
- `identity.txt` — **private** — SN/DUID/MAC/AesKey plaintext
- `SHA256SUMS` + `revert_to_factory.sh` adapted to your paths

This is YOUR printer's birth certificate. Store it somewhere safe
(encrypted backup, offline drive, whatever your paranoia level
calls for). Never put it in a public repo, a chat, or an LLM
prompt. If you lose it, you can re-capture (the printer still
works), but anything you've modified might be unrecoverable without
this baseline.

---

## See also

- `../../FINDINGS.md` §Keys recovered, §USB download mode confirmed,
  §adb-dd reflash — the full research log.
- `../../teardown-and-uart.md` — physical access to the Linux PCB.
- `../../reassembly.md` — putting it back together.
- `../../captures-manifest.md` — index of our printer's captured
  artifacts (for comparison, not copying).
- `../../keys-provenance.md` — more detail on what each key does.
- `../emmc-loader/README.md` — the SPL + Python reader/flasher stack.
