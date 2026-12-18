# MQTT payload format (SOLVED)

Payloads on every M5 MQTT topic use this wire format. Decoded
2026-12-08 from `maker_app_sample` + `libsecurity.so` RE.

## Layout

```
offset  len   content
------  ----  -------
0x00    12    magic                  "MA!\x01\x05\x01\x02\x05F\xc0\x01\x00"
0x0c     4    timestamp (LE32)       Unix epoch seconds at publish time
0x10    36    session UUID (ASCII)   e.g. "<example-session-uuid>"
0x34     4    zeros                  (reserved?)
0x38     8    nonce (LE64)           per-message counter; varies widely
0x40     N    AES-256-CBC ciphertext of PKCS7-padded UTF-8 JSON
```

**Crypto parameters:**
- Mode: AES-256-CBC with PKCS7 padding
- Key: device `AesKey` (32 bytes), stored plaintext in
  `/usr/config/param_dir/nvs_app` on the printer
- IV: **static** — `b"3DPrintAnkerMake"` (literal ASCII, located at
  `maker_app_sample:0x72c660` as a .data symbol `mqtt_aes_iv`)

The static IV + per-session fixed key means identical plaintext
prefixes produce identical ciphertext prefixes. Useful for us
(confirms format quickly); a cryptographic weakness in general but
the pin is on TLS + the `AesKey` is device-unique so it doesn't
actually expose anything over the wire.

## Example (decrypted)

Input: a 289-byte publish on `/phone/maker/<PRINTER_SN>/notice`.

Output (via `scripts/mqtt_payload_codec.py decrypt`):

```json
{
  "magic":     "4d4121010501020546c00100",
  "timestamp": 1796760926,
  "uuid":      "<example-session-uuid>",
  "nonce":     6423,
  "body": [
    {"commandType": 1003, "currentTemp": 2153, "targetTemp": 0},
    {"commandType": 1004, "currentTemp": 2205, "targetTemp": 0},
    {"commandType": 1081, "value": -1, "progress": 0},
    {"commandType": 1084, "devType": 2, "switchStatus": 0, "progress": 0}
  ]
}
```

Matches the printer's own log line
(`zz_mqtt_combination_data_3dp_json_packet:786 xdata len:224, len=219, data:[...]`)
byte-for-byte on the body — our decrypt is correct.

## commandType catalog (partial, by observation)

| commandType | Meaning (inferred) | Direction |
|---|---|---|
| 1000 | state/sub(1) printer-state | device → cloud |
| 1003 | hotend temp (currentTemp/targetTemp, 0.01 °C units) | device → cloud |
| 1004 | bed temp (same encoding) | device → cloud |
| 1005 | fan or similar (value) | device → cloud |
| 1052 | layer progress (total_layer / real_print_layer) | device → cloud |
| 1081 | print-job state (value, progress) | device → cloud |
| 1084 | auxiliary device (devType, switchStatus, progress) | device → cloud |
| 1086 | error code notify | device → cloud |
| 1001 | (speculative, from encode test) toggle/action | cloud → device |
| 1028 | breakPoint:0,value:1 — "net ok" beacon | device → cloud |

Many more exist. Extend this table by decrypting captured traffic
and grepping the printer's log (`SYSTEM`/`MQTT` modules) for the
commandType.

## Codec

`scripts/mqtt_payload_codec.py` has both directions:

```bash
# decrypt
source ~/.m5-env    # provides M5_AES_KEY_HEX
python3 mqtt_payload_codec.py decrypt <payload-hex>

# encrypt
python3 mqtt_payload_codec.py encrypt \
    <session-uuid> <ts> <nonce> '[{"commandType":...}]'
```

Round-trip verified: encode → decode returns the original JSON.

## Sending commands to the printer

With encode in hand, we can publish on topics the printer **subscribes**
to, i.e.:

- `/device/maker/<SN>/command`
- `/device/maker/<SN>/query`
- `/smart/maker/<SN>/command`
- `/server/maker/<SN>/command`

What UUID to put in the header: the printer appears to accept any
valid UUID (we have not yet seen it reject on UUID), but in practice
the mobile app uses a UUID from its own session. The timestamp should
be close to the printer's wall clock. The nonce should increment per
publish within a session to avoid replay rejection (if enforced).

**Safety**: random command-type guessing can brick a print or move
the gantry into a wall. Test with harmless `query` payloads first,
confirm the printer's log shows the parse, then extend.
