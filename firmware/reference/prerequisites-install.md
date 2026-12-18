# Prerequisites — environment setup

One place covering everything a rebuilder installs before starting
Phase 0 of REBUILD.md. Linux-first; macOS has trouble with the
Ingenic USB-boot stack.

## Host system

- **Linux**, any modern distro (Debian/Ubuntu, Fedora, Arch, NixOS).
- **4 GB RAM** minimum, **20 GB free disk** for captures + builds.
- **USB-A port** (for the printer's diagnostic USB-C — you'll use
  an A-to-C cable). If only USB-C available, a good-quality A-to-C
  cable + USB-C→A adapter works but is finicky.
- **Raspberry Pi 3B works** (tested); any Linux desktop/laptop does
  too.

## Step 1 — Package install (Debian/Ubuntu examples)

```bash
sudo apt update
sudo apt install -y \
    build-essential libusb-1.0-0-dev git \
    python3 python3-pip python3-venv python3-usb \
    android-tools-adb \
    gcc-mipsel-linux-gnu \
    openssl squashfs-tools \
    docker.io docker-compose-plugin
```

Equivalent on Fedora:

```bash
sudo dnf install -y \
    gcc gcc-c++ make libusbx-devel git \
    python3 python3-pip python3-virtualenv python3-pyusb \
    android-tools \
    mipsel-linux-gnu-gcc \
    openssl squashfs-tools \
    docker-ce docker-compose-plugin
```

## Step 2 — Python packages

For `scripts/anker-cloud/extract-auth-token.py` +
`scripts/firmware-ota/{fetch,decrypt}_firmware.py`:

```bash
pip install --user \
    pycryptodomex \
    pycryptodome \
    pyusb \
    requests
```

The Anker-protocol tooling (optional — only needed if you want to
hit Anker's cloud for OTA bundle download) also wants libflagship,
which lives in the `ankermake-m5-protocol` repo. Follow
[`protocols/install-ankerctl-from-git.md`](protocols/install-ankerctl-from-git.md)
for that install.

## Step 3 — `ingenic-usbboot`

The host-side tool that talks to the Ingenic X2000 ROM in USB
download mode:

```bash
cd ~/tools
git clone https://github.com/ballaswag/ingenic-usbboot.git
cd ingenic-usbboot
make
```

The resulting binary is `./usbboot`. You'll also stage the patched
SPL here as `spl.bin` later.

## Step 4 — U-Boot 2014.04 source (for SPL builds)

```bash
cd ~/tools
git clone https://github.com/tobunto/u-boot-2014.04.git
cd u-boot-2014.04
```

Required patches for gcc-14+ compatibility (observed; without these
the SPL build will fail with relocation / compiler errors):

```bash
# a) Fake a gcc-14 compiler.h header
cp include/linux/compiler-gcc5.h include/linux/compiler-gcc14.h

# b) spl/Makefile isn't shipped in this tree; grab from upstream
mkdir -p spl
curl -o spl/Makefile \
    https://raw.githubusercontent.com/u-boot/u-boot/v2014.04/spl/Makefile

# c) force LDSCRIPT (CONFIG_SPL_LDSCRIPT comes through empty)
# Edit spl/Makefile and insert, before any CONFIG_SPL_LDSCRIPT ref:
# LDSCRIPT := $(srctree)/arch/mips/cpu/xburst/x2000/u-boot-spl.lds

# d) add -mno-abicalls to arch/mips/config.mk SPL branch
# Find the SPL branch block and append -mno-abicalls to CFLAGS
```

Then apply our SPL changes using the files in
`scripts/emmc-loader/spl-source/`:

```bash
# Replace the eMMC SDHCI driver + SoC init with our working versions:
cp $REFDIR/scripts/emmc-loader/spl-source/spl_jzsdhci.c \
   common/spl/spl_jzsdhci.c
cp $REFDIR/scripts/emmc-loader/spl-source/soc.c \
   arch/mips/cpu/xburst/x2000/soc.c

# Configure + build
make halley5_uImage_msc2_config
export CROSS_COMPILE=mipsel-linux-gnu-
make -j1 spl/u-boot-spl.bin
```

Expected output: `spl/u-boot-spl.bin` of ~8,308 bytes.

Deploy:

```bash
cp spl/u-boot-spl.bin ~/tools/ingenic-usbboot/spl.bin
```

Alternative — if you just want our known-good patched source
without going through the manual steps, `scripts/emmc-loader/patch66.py`
is a Python script that patches a clean u-boot tree. Run it against
`common/spl/spl_jzsdhci.c` and rebuild.

### Optional: distrobox container

If you don't want to pollute your host with the MIPS toolchain, run
the build inside a container:

```bash
distrobox create --name m5dev --image debian:stable
distrobox enter m5dev -- bash -lc '
    sudo apt update && sudo apt install -y \
        build-essential gcc-mipsel-linux-gnu curl git python3
'
```

Then do the u-boot build inside the container (`distrobox enter
m5dev -- bash -lc 'cd ~/tools/u-boot-2014.04 && make …'`). Our
documentation references the container name `m5dev` from the
original research setup; your name can differ as long as you
substitute consistently.

## Step 5 — `ankermake-m5-protocol` tooling (optional)

Needed only if you'll use the Linux desktop app, `ankerctl`, or
`fetch_firmware.py` (which reads Anker's cloud for OTA bundles).

Two paths:

- **Docker:**
  [`protocols/install-ankerctl-from-docker.md`](protocols/install-ankerctl-from-docker.md).
  Isolates the Python environment and exposes a web UI for the
  stock-shape printer.
- **Git checkout:**
  [`protocols/install-ankerctl-from-git.md`](protocols/install-ankerctl-from-git.md).
  Direct install of the Python package + `libflagship` for scripting.

For the firmware-fetch flow specifically, the git install path is
easier:

```bash
cd ~/Projects
git clone https://github.com/ankerctl/ankermake-m5-protocol.git
cd ankermake-m5-protocol
pip install -e .    # or: pip install -r requirements.txt
```

Then `scripts/firmware-ota/fetch_firmware.py` can `import libflagship`.

## Step 6 — Admin login + Anker auth token (optional)

If you want to pull your printer's current OTA from Anker's cloud
(so you have a known-good plaintext firmware baseline to diff and
rebuild from):

1. Install AnkerMake's desktop slicer **once** on any machine.
2. Log into it with your AnkerMake account (same account the
   printer is registered to). This writes `login.json` somewhere
   under `~/.ankermake-slicer/` (exact path varies by OS).
3. Extract the auth token:
   ```bash
   python3 scripts/anker-cloud/extract-auth-token.py \
       --file ~/.ankermake-slicer/login.json
   ```
   (Platform-specific login.json path lookup is in the script; it
   handles Mac/Linux/Windows.)
4. Feed the token to `fetch_firmware.py` if that script wants it
   as an arg, or export as `M5_ANKER_AUTH_TOKEN=…` if following
   the env-driven flow.

Note: Anker can revoke this token. If `fetch_firmware.py` starts
returning 401s, re-run step 3 with a fresh `login.json`.

## Step 7 — verify your environment

Quick smoke tests before Phase 0:

```bash
# 1. MIPS cross-compiler works
mipsel-linux-gnu-gcc --version
# expect: gcc (some Debian/Ubuntu/Fedora build) 12.x or newer

# 2. ingenic-usbboot built
ls ~/tools/ingenic-usbboot/usbboot
# expect: an executable

# 3. Python libs
python3 -c 'import usb.core, Cryptodome.Cipher.AES, serial; print("OK")'
# expect: OK

# 4. adb works (plug in any Android device to test, if available)
adb version
# expect: version banner

# 5. Docker (if using Docker-based ankerctl)
docker run --rm hello-world
# expect: hello-world banner
```

If any step errors, fix before moving to Phase 0.

## Prerequisites — hardware (restatement from REBUILD.md)

| Item | Purpose |
|---|---|
| AnkerMake M5 printer, any firmware | the thing we're modifying |
| USB-A → USB-C cable (data, not just charging) | printer diagnostic USB-C port |
| Fine-tip soldering iron (0.4 mm) + 30 AWG wire + flux pen | one jumper on the BOOT pads |
| 3.3V USB↔TTL UART adapter (optional) | serial console; helps debug |
| Multimeter (optional) | sanity-check continuity after soldering |
| Linux host (Pi 3B or PC) | runs the SPL flasher + Python tooling |
| Home server/NAS (optional, Linux) | long-term home for custom backend + MQTT broker |

## When any of this doesn't work

Order of operations for troubleshooting:

1. **`FINDINGS.md`** — grep for the symptom. 60 KB of dated session
   notes with real failure modes + fixes.
2. **`scripts/recovery/building-your-own-backup.md` §Common gotchas**
   — the common things that trip people up.
3. **This doc §Step 7** — verify each prerequisite independently
   before assuming the problem is somewhere else.

## Minimum working set — what you MUST have before Phase 0

- `~/tools/ingenic-usbboot/usbboot` — built
- `~/tools/ingenic-usbboot/spl.bin` — patched SPL (from Step 4 or
  pulled from a known-good build)
- Python 3.11+ with `pyusb`, `pycryptodomex`, `pyserial`
- `adb` in PATH
- `openssl` in PATH
- `mksquashfs` + `unsquashfs` in PATH (for rootfs rebuild)
- `~/.m5-env` + `~/.m5-secrets/` after Phase 0 (not before)

Everything else is optional-depending-on-which-phase.
