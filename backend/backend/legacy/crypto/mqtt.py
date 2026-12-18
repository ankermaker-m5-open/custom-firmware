"""MQTT on-wire payload codec. See ankermake-m5-mqtt/docs/payload-format.md.

Wire format (64 B plaintext header + AES-256-CBC(IV=static) + PKCS7 UTF-8 JSON).
"""
from __future__ import annotations

import json
import struct
from typing import Any

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

MAGIC = b"\x4d\x41\x21\x01\x05\x01\x02\x05\x46\xc0\x01\x00"
IV    = b"3DPrintAnkerMake"  # static (literal ASCII)
HEADER_LEN = 64


def decode(key: bytes, payload: bytes) -> dict[str, Any]:
    if len(payload) < HEADER_LEN + 16:
        raise ValueError(f"payload too short: {len(payload)}")
    if payload[:12] != MAGIC:
        raise ValueError(f"bad magic: {payload[:12].hex()}")

    timestamp = struct.unpack("<I", payload[12:16])[0]
    uuid      = payload[16:52].decode("ascii", errors="replace")
    nonce     = struct.unpack("<Q", payload[56:64])[0]
    ct = payload[HEADER_LEN:]
    ct = ct[: len(ct) // 16 * 16]
    pt_padded = AES.new(key, AES.MODE_CBC, IV).decrypt(ct)
    pt = unpad(pt_padded, 16)
    try:
        body = json.loads(pt.decode("utf-8"))
    except Exception:
        body = pt.decode("utf-8", errors="replace")
    return {"timestamp": timestamp, "uuid": uuid, "nonce": nonce, "body": body}


def encode(key: bytes, uuid: str, timestamp: int, nonce: int, body: Any) -> bytes:
    if isinstance(body, (dict, list)):
        body = json.dumps(body, separators=(",", ":"))
    if isinstance(body, str):
        body = body.encode("utf-8")
    ct = AES.new(key, AES.MODE_CBC, IV).encrypt(pad(body, 16))

    header = bytearray(HEADER_LEN)
    header[0:12]  = MAGIC
    header[12:16] = struct.pack("<I", timestamp & 0xFFFFFFFF)
    uu = uuid.encode("ascii")
    if len(uu) != 36:
        raise ValueError(f"uuid must be 36 bytes ASCII, got {len(uu)}")
    header[16:52] = uu
    header[52:56] = b"\x00\x00\x00\x00"
    header[56:64] = struct.pack("<Q", nonce & 0xFFFFFFFFFFFFFFFF)
    return bytes(header) + ct
