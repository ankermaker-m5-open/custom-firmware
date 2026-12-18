# OTA bundle format

The AnkerMake M5 expects a specific crypto envelope around its
firmware zip. This is what the backend has to produce.

## On-the-wire (backend → printer)

```
+-----------------------------------------+
| AES-256-CBC(IV=16 zero bytes,           |
|            key=32B random "session_key",|
|            PAD=zero up to 16B boundary) |
|   over the plaintext firmware zip       |
+-----------------------------------------+
```

The printer gets:

- `download_url` → the above ciphertext
- `secret_key` (base64) → RSA-OAEP-SHA1 encrypt of `session_key` using
  the printer's own public key `upgrade.pub`. Each printer has its own
  RSA-1024 keypair burned into its config partition — the backend
  needs to know the public half for every printer it will serve.
- `md5` + `size` of the ciphertext

The printer:
1. `openssl rsautl -decrypt -oaep` (or lib equivalent) → session key
2. `openssl enc -aes-256-cbc -K <sk> -iv 000…` → plaintext zip
3. `unzip` → `ota_update.in` + the actual rootfs/kernel/marlin payloads
4. Stock Anker: verifies `ota_update.sig` (PKCS1v15 over `ota_update.in`).
   Our patched `upgrade_app`: skips this check. No signing needed on
   our side.
5. `upgrade_cmd` writes the inactive slot per the manifest, flips the
   `ota` pointer, reboots.

## What the backend stores

For each bundle:

```
firmware_store/<name>.zip        # ciphertext from step 1
firmware_store/<name>.zip.meta   # text:
                                 #   version=V3.3.20_3.2.2mod1
                                 #   session_key_hex=<64 hex chars>
                                 #   original_size=<bytes>
```

The session key is **per-bundle**, not per-request. One session key
encrypts the bundle at build time; the backend RSA-wraps it fresh for
each ota_ask (because each printer has its own public key).

## Build pipeline

```
plaintext zip
     │
     │  scripts/build_ota_bundle.py
     ▼
firmware_store/<name>.zip + <name>.zip.meta
     │
     │  (printer polls)
     ▼
GET /v3/hub/ota/get_rom_version
     │  reads meta, wraps session_key per-device
     ▼
response → printer downloads → AES-decrypts → flashes
```

## Signing status

Short version: we don't sign. Longer version: the stock firmware
expects a PKCS1v15-SHA256 signature on `ota_update.in` validated
against the key in `/usr/bin/fw_pub_key.pem`. Our patched
`upgrade_app` returns success from the verify wrapper unconditionally
(FINDINGS §4 in the firmware project). So:

- **For printers running v1 or v2 of our modified rootfs:** no
  signing. Backend ships unsigned bundles.
- **For stock printers:** the ota_update.sig must validate. Since we
  don't hold Anker's signing key, stock printers can't take our OTA.
  They need the SPL-write path to install v2 first.
