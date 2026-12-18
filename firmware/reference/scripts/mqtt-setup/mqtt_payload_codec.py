#!/usr/bin/env python3
"""Decode / encode AnkerMake M5 MQTT wire payloads.

Discovered 2026-12-08 from maker_app_sample + libsecurity.so RE:

WIRE FORMAT (publish/subscribe payloads on all M5 MQTT topics):

  offset  len   content
  0x00    12    magic                  "MA!\x01\x05\x01\x02\x05F\xc0\x01\x00"
  0x0c     4    timestamp (LE32)       Unix epoch seconds at publish time
  0x10    36    session UUID (ASCII)   e.g. "<example-session-uuid>"
  0x34     4    zeros
  0x38     8    nonce (LE64)           per-message, varies widely — likely
                                       a sequence counter or request id
  0x40     N    AES-256-CBC ciphertext of PKCS7-padded UTF-8 JSON
                  key = device AesKey (32 B, from nvs_app)
                  iv  = b"3DPrintAnkerMake"   (STATIC — Anker reuses it)

Example (289-byte publish on /phone/maker/<SN>/notice):

  header 64 B + ciphertext 224 B = 288 B (+1 trailing? verify in real traffic)
  plaintext (after CBC + PKCS7 strip):
    [{"commandType":1003,"currentTemp":2153,...}, ...]

Usage:
  source ~/.m5-env      # provides M5_AES_KEY_HEX; the key is never an argument
  python3 mqtt_payload_codec.py decrypt  <payload-hex | ->
  python3 mqtt_payload_codec.py encrypt  <session-uuid> <ts> <nonce> <json | ->
"""
import argparse
import json
import os
import struct
import sys
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

MAGIC = b"\x4d\x41\x21\x01\x05\x01\x02\x05\x46\xc0\x01\x00"  # "MA!" + flags
IV    = b"3DPrintAnkerMake"
HEADER_LEN = 64


def decode(key: bytes, payload: bytes) -> dict:
    if len(payload) < HEADER_LEN + 16:
        raise ValueError(f"payload too short: {len(payload)}")
    if payload[:12] != MAGIC:
        raise ValueError(f"bad magic: {payload[:12].hex()}")
    timestamp = struct.unpack("<I", payload[12:16])[0]
    uuid = payload[16:52].decode("ascii", errors="replace")
    nonce = struct.unpack("<Q", payload[56:64])[0]
    ct = payload[HEADER_LEN:]
    # Trim any trailing bytes that aren't a full block
    ct = ct[: len(ct) // 16 * 16]
    pt_padded = AES.new(key, AES.MODE_CBC, IV).decrypt(ct)
    pt = unpad(pt_padded, 16)
    try:
        body = json.loads(pt.decode("utf-8"))
    except Exception:
        body = pt.decode("utf-8", errors="replace")
    return {
        "magic":      payload[:12].hex(),
        "timestamp":  timestamp,
        "uuid":       uuid,
        "nonce":      nonce,
        "body":       body,
    }


def encode(key: bytes, uuid_str: str, timestamp: int, nonce: int, body) -> bytes:
    """Build an on-wire payload. timestamp=Unix seconds; nonce=per-msg int."""
    if isinstance(body, (dict, list)):
        body = json.dumps(body, separators=(",", ":"))
    if isinstance(body, str):
        body = body.encode("utf-8")
    ct = AES.new(key, AES.MODE_CBC, IV).encrypt(pad(body, 16))

    header = bytearray(HEADER_LEN)
    header[0:12]  = MAGIC
    header[12:16] = struct.pack("<I", timestamp & 0xFFFFFFFF)
    uu = uuid_str.encode("ascii")
    assert len(uu) == 36, f"uuid must be 36 bytes ASCII, got {len(uu)}"
    header[16:52] = uu
    header[52:56] = b"\x00\x00\x00\x00"
    header[56:64] = struct.pack("<Q", nonce & 0xFFFFFFFFFFFFFFFF)
    return bytes(header) + ct


def _hexarg(s: str) -> bytes:
    return bytes.fromhex(s.replace(" ", "").replace(":", ""))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="op", required=True)

    dec = sub.add_parser("decrypt")
    dec.add_argument("payload_hex", help="hex string, '-' for stdin (one payload per line)")

    enc = sub.add_parser("encrypt")
    enc.add_argument("session_uuid")
    enc.add_argument("timestamp", type=lambda x: int(x, 0), help="Unix epoch seconds")
    enc.add_argument("nonce",     type=lambda x: int(x, 0), help="LE64 per-msg id")
    enc.add_argument("body", help="JSON string, '-' for stdin")

    args = ap.parse_args()
    key = _hexarg(os.environ.get("M5_AES_KEY_HEX", ""))
    if len(key) != 32:
        sys.exit("M5_AES_KEY_HEX must be set to 64 hex chars; run: source ~/.m5-env")

    if args.op == "decrypt":
        lines = sys.stdin if args.payload_hex == "-" else [args.payload_hex]
        for line in filter(str.strip, lines):
            print(json.dumps(decode(key, _hexarg(line.strip())), indent=2, default=str), flush=True)
    elif args.op == "encrypt":
        body = sys.stdin.read() if args.body == "-" else args.body
        out = encode(key, args.session_uuid, args.timestamp, args.nonce, body)
        print(out.hex())


if __name__ == "__main__":
    main()
