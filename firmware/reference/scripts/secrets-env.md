# Secrets + env-file flow

How every script in this tree finds the device-specific values it
needs — without any key material or SHAs being baked into the
tree itself.

## The one-line summary

You run **`populate-secrets.sh` once**, then **`source ~/.m5-env`**
in any shell where you'll run recovery / flash / decrypt / backend
tooling. Every other script reads env vars instead of hardcoded
values.

```
┌─────────────────────────────────────────────────────────────┐
│ Phase 0 — building-your-own-backup.md                        │
│   captures: config.img, pristine_*.img, pre_gpt.bin          │
└──────────────────────┬───────────────────────────────────────┘
                       │
                       ▼
┌─────────────────────────────────────────────────────────────┐
│ populate-secrets.sh                                          │
│   extracts RSA PEMs → ~/.m5-secrets/{upgrade.key,upgrade.pub}│
│   extracts ASCII identity (SN, DUID, MAC, AesKey, Domain…)   │
│   computes sha256 of each pristine blob                      │
│   writes ~/.m5-env with M5_* exports                         │
└──────────────────────┬───────────────────────────────────────┘
                       │
                       ▼
┌─────────────────────────────────────────────────────────────┐
│  source ~/.m5-env                                            │
│  then run any of:                                            │
│      scripts/recovery/revert_to_factory.sh                   │
│      scripts/firmware-ota/decrypt_firmware.py                │
│      scripts/firmware-ota/fetch_firmware.py                  │
│      backend/scripts/push-domain-to-printer.sh                 │
│      scripts/mqtt-setup/push-cert-to-printer.sh              │
│      scripts/mqtt-setup/mqtt_payload_codec.py                │
└─────────────────────────────────────────────────────────────┘
```

## What populate-secrets.sh produces

### `~/.m5-secrets/` — extracted key files (mode 0700 dir, 0600 files)

| File | Where it came from | Used by |
|---|---|---|
| `upgrade.key` | PEM match inside `config.img`; modulus pairs with `upgrade.pub` | OTA bundle decryption |
| `upgrade.pub` | first public PEM in `config.img` | OTA session-key wrapping (backend side) |
| `rsa_private_at_0x<offset>.pem` | every private PEM found; `.pem_inventory` catalogs by offset | reference / manual inspection |
| `rsa_public_at_0x<offset>.pem` | every public PEM found | reference |
| `config.img` | copied verbatim | backend's `device_keys/<SN>/` input |
| `.pem_inventory` | one line per PEM: `<offset-hex> <kind> <path>` | manual review if role assignment is ambiguous |

### `~/.m5-env` — env file (mode 0600)

Groups:
- **Printer identity** (`M5_PRINTER_SN`, `M5_PRINTER_DUID`,
  `M5_PRINTER_MAC`, `M5_AES_KEY_HEX`, `M5_DOMAIN`, `M5_MQTT_BROKER`,
  `M5_MQTT_CLIENT_ID`)
- **Extracted key paths** (`M5_UPGRADE_KEY`, `M5_UPGRADE_PUB`,
  `M5_CONFIG_IMG`, `M5_SECRETS_DIR`)
- **Pristine capture paths** (`M5_PRISTINE_OTA_PTR`,
  `M5_PRISTINE_KERNEL`, `M5_PRISTINE_ROOTFS`, `M5_PRE_GPT`,
  `M5_BACKUP_DIR`)
- **Expected sha256s** of each pristine blob
  (`M5_PRISTINE_OTA_PTR_SHA`, `M5_PRISTINE_KERNEL_SHA`,
  `M5_PRISTINE_ROOTFS_SHA`, `M5_PRE_GPT_SHA`, `M5_CONFIG_IMG_SHA`)
- **Optional user-set** values (`M5_ADBKEY`, `M5_BACKEND_HOST`,
  `M5_BROKER_HOST`) — commented out as templates

## Cookbook: invoking each script with env vars sourced

```bash
# One-time setup
./populate-secrets.sh \
    --config-img  ~/m5-backup/config.img \
    --backup-dir  ~/m5-backup
source ~/.m5-env

# Revert printer to factory
./scripts/recovery/revert_to_factory.sh
```

```bash
# Decrypt a downloaded OTA bundle (uses your upgrade.key)
python3 scripts/firmware-ota/decrypt_firmware.py     # M5_UPGRADE_KEY, M5_FIRMWARE_DIR
```

```bash
# Fetch your printer's current OTA from Anker's cloud
python3 scripts/firmware-ota/fetch_firmware.py       # M5_PRINTER_SN, M5_PRINTER_MAC
```

```bash
# Push the backend domain redirect to your printer
../../backend/scripts/push-domain-to-printer.sh certs/ca.crt   # M5_BACKEND_HOST
```

```bash
# Install the local broker's CA on the printer
./scripts/mqtt-setup/push-cert-to-printer.sh \
    mosquitto/certs/ca.crt                           # M5_BROKER_HOST
```

```bash
# Decode a captured MQTT frame
xxd -p -c0 captured_frame.bin | python3 scripts/mqtt-setup/mqtt_payload_codec.py decrypt -   # M5_AES_KEY_HEX
```

## How values map back to source

Every value in `~/.m5-env` traces to one of these:

| Env var | Where it came from | How populate-secrets.sh extracts it |
|---|---|---|
| `M5_PRINTER_SN`       | suffix of `MqttClientId=…` in `config.img`  | text after the last `_` |
| `M5_PRINTER_DUID`     | live printer's `nvs_app` (not in `config.img`) | empty unless you pass `--nvs-app <pulled file>` |
| `M5_PRINTER_MAC`      | `config.img` plaintext field `MqttPwd=…`    | `strings config.img | grep ^MqttPwd=` (MAC hex is the printer's MQTT password) |
| `M5_AES_KEY_HEX`      | `config.img` plaintext field `AesKey=…`     | `strings config.img | grep ^AesKey=` |
| `M5_DOMAIN`           | `config.img` plaintext field `Domain=…`     | same pattern |
| `M5_MQTT_BROKER`      | `config.img` plaintext field `MqttBroker=…` | same pattern |
| `M5_UPGRADE_KEY`      | PEM block in `config.img`, PRIVATE, whose modulus matches the PUBLIC key at the first public offset | Python PEM-boundary regex + modulus pairing via `openssl rsa -modulus` |
| `M5_UPGRADE_PUB`      | first PUBLIC PEM in `config.img`            | Python PEM-boundary regex |
| `M5_PRISTINE_*_SHA`   | sha256 of corresponding pristine capture file | `sha256sum pristine_*.img` |

## Rotation

If any value ever leaks or needs refreshing:

```bash
# Re-run the populate script. Overwrites ~/.m5-env + ~/.m5-secrets/*
# atomically. Downstream scripts don't need to change.
./populate-secrets.sh --config-img ~/m5-backup/config.img --backup-dir ~/m5-backup
source ~/.m5-env
```

If the config.img itself needs refreshing (e.g. you re-captured
after a firmware update changed its layout), re-run Phase 0 from
`scripts/recovery/building-your-own-backup.md` to produce a new
config.img + pristine blobs, then re-run populate.

## Privacy rules

- `~/.m5-env` and `~/.m5-secrets/` MUST remain on your own machine.
  Never check in, commit, push, upload, paste, or send to any
  external service (LLMs included).
- Never share the output of `env | grep M5_` — the env file's
  whole purpose is to hold device-identifying + key-adjacent values
  in one spot where you can protect them.
- Your `~/.m5-env` is a prime target for backup: treat it the same
  way you treat a SSH private key or an API secret.

## Optional overrides

| Env var | Default | Used by |
|---|---|---|
| `M5_FIRMWARE_DIR` | `~/m5-firmware` | OTA download + decrypt output |
| `M5_SPL_BIN` | `~/tools/ingenic-usbboot/spl.bin` | every `emmc-loader/` tool |
| `M5_OUT_DIR` | `~/dtout` | `emmc-loader/` output |
| `M5_RESEARCH` | `~/m5-research` | your own research folder (`../captures-manifest.md`): `marlin/re/check_homing.py`, `marlin/scripts/package.sh` |
| `M5_STOCK_BIN` | `$M5_RESEARCH/decrypted-firmware/.../boost/v3.1.25/boost_firmware.bin` | the stock Marlin image for the decode checks |
| `M5_CAPTURES_DIR` | `$M5_RESEARCH/captures` | `analysis/verify_claims.py` |
| `M5_PROTOCOL_DIR` | this repo | where `libflagship` is imported from |
| `M5_REGION` | ankerctl config, else `us` | OTA fetch |
| `M5_ADB` | `adb` | cert/domain push scripts |
| `M5_FORCE_REVERT` | `0` | skips the pristine-slot check in `revert_to_factory.sh` |

Nothing in this tree hardcodes a serial number, key, host or home directory.

**Verified interop:** populate-secrets.sh extracts the four PEMs
from `config.img` byte-identical to the keys recovered by hand from the
same dump during the research (same keypairs via modulus check). `decrypt_firmware.py` runs
successfully against the research workstation's data using the
extracted upgrade.key — tested 2026-12-10, 5-of-5 component md5
matches on a real OTA bundle.

**Verified recovery:** the new `revert_to_factory.sh` sends exactly
the same four ADB commands as the research-era version it replaced
(`adb devices`, `adb push`, `adb shell dd`, `adb shell head|od`),
with these behavioral upgrades:
- reads `$M5_PRISTINE_OTA_PTR` from env instead of a sibling file
- verifies `$M5_PRISTINE_OTA_PTR_SHA` before writing
- uses `${ADB:-adb}` instead of `distrobox enter m5dev -- adb` so
  it runs anywhere without a distrobox container

## What's NOT in the env file

- The RSA PRIVATE KEY BYTES — always kept as a file at
  `$M5_UPGRADE_KEY`, never in the env. Scripts pass the **path** as
  an argument.
- Anker's signing key (we don't have it; nothing to put).
- The backend's TLS server key — that's a deployment-side secret
  in the backend repo, not a device secret.
- The ADB keypair — generated separately via
  `firmware-images/_gen_adb_keypair.py`; env has optional path
  pointers you can uncomment after generating.

## When you don't have config.img yet

If you're reading this before running Phase 0 — populate-secrets.sh
will refuse to run without a real config.img (there's nothing to
extract from). See `scripts/recovery/building-your-own-backup.md`
for how to capture one from your printer via the SPL + USB-download
route.

**Alternative starting point** if your printer already boots and
has adb root: pull `/dev/mmcblk0p6` (the config partition) directly
via `adb shell dd`:

```bash
adb root
adb shell 'dd if=/dev/mmcblk0p6 of=/tmp/config.img bs=1M count=8'
adb pull /tmp/config.img ~/m5-backup/config.img
```

Then run populate-secrets.sh with that path.
