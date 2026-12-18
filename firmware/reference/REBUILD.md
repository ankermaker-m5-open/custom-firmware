# REBUILD — cold-start walk-through

Start here if you've never read any of this project's design docs
before. This is the linear "zero knowledge → working custom stack"
guide. Each phase points at the doc(s) that go deep.

The whole arc takes **20-40 hours of focused work** depending on
soldering skill + Linux experience. Most of it is unattended runs
(the SPL flash alone is ~80 minutes); hands-on time is ~8 hours.

## Who this is for

You own an AnkerMake M5. You want to:

- Replace Anker's cloud-tied Linux userspace with a self-hosted stack
- Keep your printer working offline or on your own VPN
- Be able to revert to stock at any point

You should be comfortable with:

- Opening consumer electronics + fine soldering (one small bridge)
- Linux admin (systemd, docker-compose, adb)
- Python + a terminal

You do NOT need to know in advance:

- MIPS assembly
- Anker's internal protocols
- The specific firmware structure
- Cryptography beyond "there are RSA + AES keys"

Everything about the printer you need is in this `reference/` tree.

## What you end up with

A printer that:
- **No longer dials Anker's cloud for anything.**
- **Boots a user-controlled Linux userspace** from a slot you flashed.
- **Serves Moonraker-compatible APIs** to any slicer on your LAN
  (future, once the Go agent lands; today: you can control via the
  legacy-mode backend).
- **Streams telemetry + camera to your own backend** running on your
  own hardware.
- **Can be reverted to stock in ~5 seconds** while one slot still holds the
  pristine firmware. If you reflash both slots, restoring takes a `dd` first.

A sibling deployment:
- **`custom-firmware/backend`** on your home server — a Python FastAPI
  app that serves both legacy (stock printers) and modern (custom-
  firmware printers) over the same process.
- **Local Mosquitto broker** that your printer talks to instead of
  Anker's cloud (phase-3 MQTT redirect).

## Prerequisites — hardware

| Item | Why |
|---|---|
| AnkerMake M5 printer, any firmware revision | the thing we're modifying |
| Fine-tip soldering iron (0.4mm tip, lead-free solder) | one small jumper on the Linux PCB |
| USB-A → USB-C cable (data, not just charging) | printer's diagnostic USB-C port |
| Linux host (Raspberry Pi 3B works; any Linux machine with USB does) | runs the SPL flasher and USB-boot tooling |
| 3.3V USB↔TTL UART adapter (optional) | serial console; helpful for debugging but not required for the happy path |
| Thin wire-wrap wire (30 AWG) + flux pen | the BOOT-pad jumper |
| Multimeter (optional) | sanity-check continuity after soldering |
| Home server / NAS / spare PC (Linux) | runs the custom backend + MQTT broker long-term |

## Prerequisites — software on the admin/dev machine

Full setup is in [`prerequisites-install.md`](prerequisites-install.md).
Quick version:

```bash
sudo apt install -y \
    build-essential libusb-1.0-0-dev git \
    python3 python3-pip python3-venv python3-usb \
    android-tools-adb gcc-mipsel-linux-gnu \
    openssl squashfs-tools \
    docker.io docker-compose-plugin
pip install --user pycryptodomex pyusb requests
```

Plus:

- **`ingenic-usbboot`** (ballaswag fork):
  `git clone https://github.com/ballaswag/ingenic-usbboot.git && cd ingenic-usbboot && make`
- **u-boot source + patches** for the SPL build: see
  [`prerequisites-install.md`](prerequisites-install.md) §Step 4 for
  the gcc-14 compatibility patches + build recipe.
- **SPL source**: our working `spl_jzsdhci.c` + `soc.c` are at
  `scripts/emmc-loader/spl-source/`. Drop in place of upstream, then
  build.
- **`ankermake-m5-protocol`** (optional, only if hitting Anker's
  cloud for OTA bundles): see
  [`protocols/install-ankerctl-from-git.md`](protocols/install-ankerctl-from-git.md).

## Prerequisites — knowledge checkpoints

Before each phase, you should be able to skim-read the pointed-at
doc without getting lost. If you need to go deeper before starting,
`FINDINGS.md` has the full dated research log (60 KB; read the
headings first, dive in where you want).

---

# The phases

## Phase 0 — Capture your pristine baseline + populate env ⭐ (DO THIS FIRST)

**Why:** Every printer has device-unique keys (RSA keypair, MQTT
AesKey, SN/DUID/MAC) burned into its `config` partition. Without
your own capture, you can't recover from any later mistake. Treat
this as the step that earns you the right to modify anything.

**Time:** 2-4 hours (mostly watching capture scripts run between
power-cycles).

**Read first:** `scripts/recovery/building-your-own-backup.md`

**Do:**

1. Teardown: open the head module, reach the Linux PCB
   (see `teardown-and-uart.md`).
2. Solder a short jumper across BOOT lands **1 and 2** (NOT 1+3,
   which bricks USB enumeration). Permanent bridge is fine and is
   what our reference printer uses.
3. Connect your Linux host to the top USB-C port on the head.
4. Power-cycle into USB download mode (**wait for the fans to fully
   stop between power-off and power-on**, or USB enumeration stays
   borked).
5. Deploy the patched SPL + run the Python readers to capture:
   - `pre_gpt.bin` (SPL + u-boot + GPT, 1 MiB)
   - `pristine_ota_pointer.bin` (OTA slot pointer, 1 MiB)
   - `pristine_kernel.img` (8 MiB active kernel)
   - `pristine_rootfs.img` (64 MiB active rootfs)
   - `config.img` (8 MiB — **your device's keys live here**)
6. **Run `scripts/populate-secrets.sh`** to extract RSA keys +
   plaintext identity from `config.img`, compute sha256s of the
   pristine blobs, and write everything to `~/.m5-env` +
   `~/.m5-secrets/`. All downstream scripts read these env vars.
7. `source ~/.m5-env` in any shell that'll run recovery / flash /
   decrypt tooling.

**Scripts you'll run:**
- `scripts/emmc-loader/pyread.py` (read eMMC regions via SPL + USB)
- `scripts/emmc-loader/pyloop.sh` (auto-run harness between
  power-cycles)
- `scripts/populate-secrets.sh` (extract to env + secrets dir;
  full flow doc: `scripts/secrets-env.md`)

**Verify:** sha256sum each capture against a second read of the same
range. If they match, your SPL path is reliable.

**Rollback:** nothing to roll back from yet; you've only captured.

**You now own:** a complete recovery baseline specific to YOUR
printer. Store it offline. Encrypt if paranoid. Don't share.

---

## Phase 1 — First-root via SPL flash of the modified rootfs

**Why:** On stock firmware, `adbd` only runs if `maker_app_sample`
or `factory_test_5x` is already running, and both run AFTER
`S90usb` — so ADB is effectively disabled. You can't just `adb root`
your way in. The way in is the SPL + USB-download path: flash a
modified rootfs that enables ADB-at-boot, then every subsequent
iteration is via ADB.

**Alternative path considered:** `factory_test_5x` is triggered at
boot if a specific marker file exists; see FINDINGS §8e for whether
this works without opening the printer. For most people, the SPL
flash path is cleaner.

**Time:** 2 hours (80 min flash + prep + verification).

**Read first:** `firmware-images/modified-README.md`
+ `firmware-images/FLASH_v2_INSTRUCTIONS.md`

**Do:**

1. Build the v2 modified rootfs (see `firmware-images/README.md`
   §Reproducible build recipe):
   - Extract pristine rootfs2.img with `unsquashfs`
   - Patch `/usr/bin/upgrade_app` (3 MIPS instructions at offset
     `0xd794` — makes RSA verify unconditional pass)
   - Replace `/etc/init.d/S90usb` with the patched version
     (always-on adbd)
   - Add `/etc/init.d/S22override_mqtt_cert` (persistent MQTT cert
     bind-mount — matters later in Phase 4)
   - Generate a fresh ADB keypair with `firmware-images/_gen_adb_keypair.py`
   - Drop the pubkey at `/adb_keys` in the rootfs
   - `mksquashfs` with the exact parameters in `modified-README.md`
     (comp=lzo, blocksize=131072, no-xattrs)
2. Flash the built `rootfs.img` to the **inactive slot** (LBA 18432)
   via the SPL writer: `scripts/emmc-loader/pyflash.py 18432 rootfs.img`.
   Takes ~80 minutes, unattended, as long as BOOT 1+2 are bridged.
3. Flash a new `ota.img` pointer that selects `kernel` (slot A) instead
   of `kernel2` (slot B):
   ```bash
   printf 'ota:kernel\n' > my_ota_pointer.bin
   dd if=/dev/zero bs=1 count=1048565 >> my_ota_pointer.bin
   python3 scripts/emmc-loader/pyflash.py 296960 my_ota_pointer.bin
   ```
4. **Release the BOOT short** (or leave it bridged — the printer
   boots Linux normally either way on observation from this
   hardware revision; a permanent 1+2 bridge is a valid long-term
   choice). Power-cycle.
5. Install your ADB keypair on the admin host:
   ```bash
   mkdir -p ~/.android
   cp m5_adbkey     ~/.android/adbkey
   cp m5_adbkey.pub ~/.android/adbkey.pub
   chmod 0600 ~/.android/adbkey
   ```
6. Connect over USB-C, `adb devices` should show the printer,
   `adb root` should succeed:
   ```bash
   adb devices                    # printer appears
   adb root                       # should return silently
   adb shell id                   # uid=0(root)
   ```

**Scripts you'll run:**
- `scripts/emmc-loader/pyflash.py` (SPL flasher)
- `firmware-images/_gen_adb_keypair.py` (ADB keypair gen)
- `mksquashfs` from `squashfs-tools` package

**Verify:**
- `adb shell cat /etc/version` — should match the firmware version
  you based your build on.
- `adb shell mount` — rootfs mounted ro from `/dev/mmcblk0p2` (the
  inactive-becomes-active slot).

**Rollback:** `bash scripts/recovery/revert_to_factory.sh` (adapted to
your paths) — writes `pristine_ota_pointer.bin` back to LBA 296960,
reboots. ~5 seconds. Non-destructive.

**You now have:** root on your printer via ADB. From here, every
remaining iteration is via `adb push` + `adb shell`, not SPL. To reflash the
whole system in about 15 seconds, see `fast-reflash.md`.

---

## Phase 2 — Decode your Anker OTA bundles (optional, recommended)

**Why:** You want to understand the format Anker ships + have
plaintext firmware to diff against. Also: future rebuilds pull from
Anker's cloud for a fresh baseline.

**Time:** 1 hour.

**Read first:** `custom-firmware/backend/docs/firmware-pkg-format.md` + `FINDINGS.md` §3-5.

**Do:**

1. Log into Anker's slicer at least once to populate its `login.json`.
2. Extract your auth token:
   ```bash
   python3 scripts/anker-cloud/extract-auth-token.py \
     --file ~/.ankermake-slicer/login.json
   ```
3. Fetch the current OTA bundle for your printer:
   ```bash
   source ~/.m5-env
   python3 scripts/firmware-ota/fetch_firmware.py
   python3 scripts/firmware-ota/fetch_ota_response.py
   ```
4. Decrypt it with YOUR `upgrade.key` (from Phase 0):
   ```bash
   python3 scripts/firmware-ota/decrypt_firmware.py   # uses M5_UPGRADE_KEY
   ```
5. It extracts to `$M5_FIRMWARE_DIR/decrypted` — you'll see `ota_update.in` + per-component
   files (xImage, rootfs.squashfs, Marlin, nozzle, etc.).

**Scripts you'll run:**
- `scripts/anker-cloud/extract-auth-token.py`
- `scripts/firmware-ota/fetch_firmware.py`
- `scripts/firmware-ota/decrypt_firmware.py`

**Verify:** `md5sum` each decrypted component against its entry in
`ota_update.in`.

**You now have:** plaintext stock firmware you can diff, examine,
and use as the baseline for future rebuilds.

---

## Phase 3 — Set up the local MQTT broker + printer redirect

**Why:** Phase 1's modified rootfs includes `S22override_mqtt_cert`
which makes a staged cert persistent. But you still need to actually
redirect the printer to your broker and install the trust anchor.

**Time:** 1 hour.

**Read first:** `mqtt-broker-setup.md`, `mqtt-payload-format.md`,
`mqtt-persistence-reflash.md`, `scripts/mqtt-setup/` (whole dir).

**Do:**

1. Decide where the broker will run (home server IP; MUST be
   reachable from the printer's LAN).
2. Generate self-signed CA + server cert whose SAN matches whatever
   hostname you'll write into the printer's `Domain`:
   ```bash
   cd scripts/mqtt-setup
   ./gen-self-signed.sh my-broker.local
   ```
3. Drop the certs into `mosquitto/certs/`, `docker compose up -d`.
4. Push the CA cert into the printer's `/usr/data/override/`:
   ```bash
   ./push-cert-to-printer.sh mosquitto/certs/ca.crt my-broker.local
   ```
   The modified rootfs's `S22override_mqtt_cert` bind-mounts this
   over `/usr/bin/make-us.crt` at every boot.
5. Rewrite the printer's `Domain` and `MqttBroker` in `nvs_app`
   to point at your broker/backend:
   ```bash
   adb shell "sed -i 's|Domain=.*|Domain=https://my-backend.local:8443|' /usr/config/param_dir/nvs_app"
   adb shell "sed -i 's|MqttBroker=.*|MqttBroker=ssl://my-broker.local:8789|' /usr/config/param_dir/nvs_app"
   adb reboot
   ```
6. On your broker: `docker logs mosquitto` should show the printer
   subscribing to `/device/maker/<SN>/command` and publishing on
   `/phone/maker/<SN>/notice`.

**Scripts you'll run:**
- `scripts/mqtt-setup/gen-self-signed.sh`
- `scripts/mqtt-setup/push-cert-to-printer.sh`
- `scripts/mqtt-setup/mqtt_payload_codec.py` (analysis / verification)

**Verify:**
```bash
# Should decode cleanly with your printer's AesKey
source ~/.m5-env
mosquitto_sub -h "$M5_BROKER_HOST" -p 8789 -t "/phone/maker/$M5_PRINTER_SN/notice" \
    --cafile mosquitto/certs/ca.crt -F '%x' \
  | python3 scripts/mqtt-setup/mqtt_payload_codec.py decrypt -
```

**Rollback:** `adb shell sed` the Domain/MqttBroker back to Anker's
values. Or flip OTA pointer to pristine.

**You now have:** your printer talking exclusively to your local
broker. Anker's cloud cannot reach the printer; the printer is not
dialing Anker's cloud.

---

## Phase 4 — Set up the custom backend

**Why:** Something has to accept the printer's `/v3/hub/*` HTTPS
polls + translate MQTT traffic for apps. That's `custom-firmware/backend`.

**Time:** 1 hour.

**Read first:**
`../docs/backend-reconciliation.md` + `custom-firmware/backend/README.md`

**Do:**

1. Clone or reach the backend repo at `custom-firmware/backend/`
   (it's a fork of `ankermake-m5-backend` initialized during 19b).
2. `cp .env.example .env`; set `LEGACY_MODE=true` (default; the
   Anker-shape stack mounts).
3. Drop your TLS cert into `certs/` — must match the hostname in the
   printer's `Domain` value.
4. Install your printer's provisioning files:
   ```
   device_keys/$M5_PRINTER_SN/upgrade.pub        ← from Phase 0
   device_keys/$M5_PRINTER_SN/aes_key.hex        ← AesKey from Phase 0, as hex
   ```
5. `docker compose up -d` or `uvicorn backend.main:app` locally.
6. `curl -k https://my-backend.local:8443/healthz` → `{"ok":true, "legacy_mode":true}`.

**Scripts you'll run:**
- `custom-firmware/backend/scripts/push-domain-to-printer.sh` (if Domain is
  still pointing at Anker)
- `custom-firmware/backend/scripts/build_ota_bundle.py` (when you want to push
  a new OTA; optional)

**Verify:**
- Backend logs show `ota_ask sn=$M5_PRINTER_SN current=V3.3.20_3.2.2`
  within 15 seconds of printer reboot.
- `curl -k -H 'Authorization: Bearer <YOUR_APP_TOKEN>' https://my-backend.local:8443/api/v1/printers`
  returns your printer.

**You now have:** a working backend. Stock-shape apps can talk to it.
Phase-5 (next) adds the agent-side improvements when the Go agent
ships.

---

## Phase 5 — (future) Deploy the custom Go agent

This phase hasn't shipped yet. The design is done (see
`../docs/design/`); code is pending. When it lands:

**Will replace** the entire Anker userspace running on the printer
side — the `maker_app_sample` + libzzlog + MQTT client + upgrade_app
pipeline — with a single Go binary (`m5-agent`) that speaks
JSON-RPC 2.0 to the backend.

**Milestones:**
- Agent scaffolded (TO-DO Phase-1 code)
- `m5-lcd` process bringup (LVGL)
- First end-to-end print via native agent (instead of Anker-shape
  compat layer)

Until then: your printer keeps running the modified-stock rootfs
from Phase 1. Everything works; it's just not yet the custom native
agent.

---

## Phase 6 — (future, Phase 5+) Mobile app + VPN

Also not shipped. Design is locked (native SwiftUI first); code
pending.

Scope when it ships:
- iOS app talks to your backend via a user-owned VPN (Tailscale /
  Headscale / WireGuard / ZeroTier — your choice).
- Native push via APNs for fatal faults + filament runout + print
  complete + nozzle disconnect.
- **No public web endpoint.** The backend only accepts inbound
  connections from your LAN + whatever VPN you run.

---

## Rollback at any point

```bash
# Flips the OTA pointer back to the pristine slot. ~5 seconds. Refuses if that
# slot no longer holds your pristine rootfs.
# Printer boots as stock on next power-cycle.
bash my-m5-backup/revert_to_factory.sh
```

Works from Phase 1 onwards (once you have ADB access).

Before Phase 1 (printer unbootable, no ADB): use the SPL path from
Phase 0 to write `pristine_ota_pointer.bin` back to LBA 296960.

For a bootloader-level brick (Phase 0 pre-GPT damaged): write
`pre_gpt.bin` back to LBA 0..2047 via `pyflash.py` with
`ALLOW_GPT=1`.

---

## Reference material — what's where

If you get stuck, hit these in order:

1. **`REBUILD.md`** (this file) — the linear walk-through.
2. **`FINDINGS.md`** — ~60 KB of dated session notes with the full
   research log. Find the section matching what you're stuck on.
3. **The dedicated doc** for your phase — pointed at above.
4. **`scripts/README.md`** — operator manual for every script.
5. **`decisions.md`** — WHY we chose each path; useful when a
   decision point feels arbitrary.
6. **`session-log.md`** — the narrative of how the project evolved.

For protocol specifics:

| Topic | Doc |
|---|---|
| MQTT wire format    | `mqtt-payload-format.md` |
| OTA crypto envelope | `custom-firmware/backend/docs/firmware-pkg-format.md` |
| Anker `/v3/hub/*`    | `custom-firmware/backend/docs/api-printer.md` |
| libflagship         | `protocols/libflagship.md` |
| P2P (PPPP)          | `spec-pppp.stf` + `scripts/analysis/{demo,parse}-pppp.py` |
| Marlin link         | `../docs/marlin/anker-custom-mcodes.md` |
| Marlin source       | `firmware-images/anker-gpl-marlin-patches/` (Anker's GPL drop) |

---

## Known gaps (where this doc can't help)

- **Nozzle MCU reflashing** — deferred to Phase 4+ (`../docs/ota/our-requirements.md`).
  Reflashing the nozzle is a known brick vector; we chose not to.
- **mlboot modification** — permanently excluded (`../docs/ota/brick-vectors.md`).
  No OTA path for this component.
- **Second printer per deployment** — multi-printer support is
  Phase 5+. For now, one SN per backend.
- **Air-gapped operation** — the backend needs outbound to APNs/FCM
  for push notifications (optional); everything else is LAN-only.

---

## Safety + privacy checklist

Before sharing any artifact from this work:

- [ ] No PEM files from `my-m5-backup/keys/` leave your machine
- [ ] No plaintext `AesKey`/`MqttClientId`/`MqttPwd` in a PR, chat,
      LLM prompt, or commit
- [ ] No `config.img` in any public location
- [ ] No printer `SN`/`DUID`/`MAC` in logs you're going to post
- [ ] If sharing debug logs, grep for the above patterns first +
      redact

Rule of thumb: anything that came out of YOUR `config.img` is
private. Anything from the pristine rootfs2 or the OTA pipeline
mechanisms (crypto algorithms, offsets, structure) is shareable.

---

## Legal

You own your printer. What you do with its firmware is your call.
This work is published as an exercise of your right to modify
software running on hardware you've paid for. That said:

- These modifications void any warranty.
- Firmware updates from Anker that land AFTER your rootfs change
  may re-flash the slot you're running from and un-do your mods.
- Nothing in this documentation includes Anker's signing keys —
  we don't have them, we can't sign stock-compatible images.

---

## Version

v1 — 2026-12-09. Walk-through covers Phases 0-4 (shipped). Phases 5-6
are forward-looking (design complete, code not yet shipped).
