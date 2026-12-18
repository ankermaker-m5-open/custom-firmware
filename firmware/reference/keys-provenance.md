# Key material — structure + exchanges (no key values)

This document describes **how key material is organized and used**
inside the M5's firmware stack, and **how the crypto exchanges
work** at each boundary. It intentionally contains **no key bytes,
no fingerprints, and no pointers to any specific device's keys** —
each printer has its own device-unique material and you capture it
on your own device per `scripts/recovery/building-your-own-backup.md`.

## What's where on the device

The M5 keeps all its key material in one place: the `config`
partition (p6 of the eMMC, ~8 MiB). The layout inside `config.img`
is ESP-IDF-style NVS. A filename directory lists keys-of-keys:

| Filename reference | Role |
|---|---|
| `upgrade.pub` | RSA-1024 public key. Server-side half of the OTA session-key wrap. |
| `upgrade.key` | RSA-1024 private key. Printer-side half. |
| `marlin.key`  | RSA key associated with Marlin-side signing (historical; our stack doesn't flash Marlin). |
| `tmp.key`     | RSA key, role not yet fully characterized. |
| `AesKey`      | 32-byte AES-256 key for the MQTT payload codec. |
| `MqttClientId` | Client-id used when connecting to the MQTT broker. |
| `MqttPwd`      | MQTT password. |
| `Domain`, `MqttBroker` | HTTPS and MQTT endpoints the printer dials. |

**All of these are device-unique.** Each printer ships with its own
RSA keypair burned at manufacture. The AES key + MQTT credentials
are derived from printer-unique state.

The PEM blobs for the RSA keys and the plaintext ASCII for the
other fields live at known offsets inside `config.img`. The offsets
are a property of the firmware revision and the NVS layout —
**structural, not device-specific** — but the bytes at those offsets
are what you must not copy or share.

## Where to put keys you capture (operator guidance)

- Store captured key material **outside** any project tree that
  might be committed, pushed, or shared.
- Encrypt at rest if your threat model calls for it.
- When you need a key at runtime (e.g. feeding `upgrade.key` to a
  decrypt script), pass it as a file path argument. Don't paste
  into shells, config repos, logs, or LLM prompts.
- Rotate on suspected exposure: Anker's design doesn't expect
  rotation, but on the printer side the private key is just a file
  at a known path — overwriting it works if you re-provision the
  cloud side at the same time.

## Exchange 1 — OTA bundle decrypt

```
BACKEND                                     PRINTER
=======                                     =======

generate: session_key := random 32 bytes
encrypt:  bundle_ct := AES-256-CBC(
              key = session_key,
              iv  = 16 zero bytes,
              data = pad_zero_to_16(bundle_plaintext_zip)
          )

wrap:     secret_key_b64 := base64(
              RSA-OAEP-SHA1-encrypt(
                  session_key,
                  this_printer.upgrade_pub)
          )

respond to /v3/hub/ota/get_rom_version with:
  { download_url, md5, size, secret_key (base64), ... }
────────────────────────────────────────────▶
                                            fetch download_url   ─────────▶ bundle_ct
                                            session_key := RSA-OAEP-SHA1-decrypt(
                                                              base64_decode(secret_key),
                                                              this_printer.upgrade_key)
                                            plaintext_zip := AES-256-CBC-decrypt(
                                                              bundle_ct, session_key,
                                                              iv = 16 zero bytes)
                                            verify + extract, then flash per ota_update.in
```

The backend only ever learns the printer's **public** half of the
RSA key (part of per-device provisioning); the private half never
leaves the device.

One nuance: stock firmware ALSO verifies a PKCS1v15-SHA256 signature
of `ota_update.in` against a public key baked into the rootfs. We
don't hold Anker's signing key, so stock printers can't take our
bundles. The modified `upgrade_app` in our rootfs neutralizes that
verify — it's documented at `firmware-images/modified-README.md`
as a three-instruction patch. The AES/RSA layers are intact; only
the PKCS1v15 verify is bypassed.

## Exchange 2 — MQTT payload crypt

Every message in both directions on the MQTT topics follows the
same wire format:

```
┌─────────────────────────────────────────────────┐
│  64-byte plaintext header                       │
│    magic (12B) | timestamp (4B LE) |            │
│    session UUID (36B ASCII) | zeros (4B) |      │
│    nonce (8B LE)                                │
├─────────────────────────────────────────────────┤
│  AES-256-CBC ciphertext                         │
│    key = device.AesKey (32 bytes)               │
│    iv  = 16 bytes of ASCII literal (static)     │
│    data = PKCS7-padded UTF-8 JSON body          │
└─────────────────────────────────────────────────┘
```

The IV is a static ASCII string, the SAME for every message on
every printer. Key varies per device.

**Consequences:**
- Identical plaintext prefixes produce identical ciphertext prefixes
  across different messages from the same printer (because IV is
  fixed). Cryptographically a weakness in general; practically
  harmless here because TLS wraps the channel and the key is
  device-unique.
- The AES key is the same for inbound (device → cloud) and outbound
  (cloud → device) traffic. One shared key per device.

## Exchange 3 — `maker_app.log` + libzzlog streams

Every record in Anker's rolling encrypted log files uses:

```
AES-128-CBC with PKCS5 padding, per 80-byte record
  key = log_key[0:16]
  iv  = log_key[16:32]
```

The `log_key` is a 32-byte static array baked into libzzlog; it
is **not device-unique** — every M5 running the same libzzlog
version uses the same log key. Which means log decryption is a
one-time research task, not a per-device setup.

`scripts/analysis/decrypt_maker_app_log.py` does the whole stream.

## Exchange 4 — TLS pinning

The printer's libcurl is configured with `CURLOPT_CAINFO=
/usr/bin/make-us.crt`, a self-signed root Anker installed at
manufacture. Any server cert chained to that CA is accepted; any
other CA (including the system defaults) is rejected.

**Our bind-mount trick** replaces `/usr/bin/make-us.crt` with our
own root certificate at boot (see
`firmware-images/modified-README.md` §S22override_mqtt_cert). The
printer then accepts certs chained to our CA and refuses certs
chained to Anker's CA — the exact inverse of stock.

No private key material is involved on the printer side for this
flow; the printer is a pure TLS client.

## Rotation surface (if you're designing a replacement)

Any new stack we build should let the user rotate freely. Minimum
rotation surface:

| Credential | Per-device? | Rotation cost (new stack) |
|---|---|---|
| Agent-backend bearer token | per-printer | regenerate, re-push |
| Backend server TLS cert | per-deployment | re-issue + re-stage |
| Agent client cert (mTLS, Phase 5+) | per-printer | re-issue + re-stage |
| App user session token | per-user | normal OAuth refresh |

The new stack (see `../docs/design/config-schema.md`) keeps
secrets in a single vault file inside `m5-agent`, sealed to the hardware IDs — rotation becomes a
write to one file, not a reboot-level operation.

## Rules

- **Never** copy a key into any shared project tree, commit, PR, or
  LLM prompt.
- **Never** quote key bytes in any doc, even "redacted"-looking
  prefixes. Hex prefixes narrow search space and leak information
  about the keyspace.
- **Always** refer to keys by their ROLE (`upgrade.key`, `AesKey`)
  or OFFSET, not by their value or their path on a specific machine.
- If you must share a diagnostic log that references crypto flow,
  scrub it the same way you'd scrub a stack trace: redact values,
  keep structure.

## Threat model

An attacker with physical access to any specific printer can
extract that printer's keys. They cannot use those keys against any
OTHER printer, because every device has unique material. Our stack
goes further and removes public-internet reachability altogether
(`../docs/security/tls-and-vpn.md` §Network invariants), so even a
compromised device identity can only reach a user's own LAN or VPN.

This is as strong as the hardware allows without a proper TPM or
secure enclave, which the M5 does not have. See
`../docs/security/tls-and-vpn.md` for the full threat/mitigation
table.
