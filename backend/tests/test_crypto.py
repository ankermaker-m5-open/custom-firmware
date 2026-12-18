"""Crypto roundtrip tests. These don't touch the network or the FS.

The crypto modules live under backend/legacy/crypto now; tests exercise
them directly without going through the FastAPI stack.
"""
from __future__ import annotations

import os

from backend.legacy.crypto import firmware_pkg, mqtt


def test_mqtt_roundtrip_small():
    key = os.urandom(32)
    uuid = "aabbccdd-eeff-0011-2233-445566778899"
    ts = 1_700_000_000
    nonce = 42
    body = [{"commandType": 1003, "currentTemp": 2153}]
    wire = mqtt.encode(key, uuid, ts, nonce, body)
    out = mqtt.decode(key, wire)
    assert out["uuid"]      == uuid
    assert out["timestamp"] == ts
    assert out["nonce"]     == nonce
    assert out["body"]      == body


def test_mqtt_rejects_bad_magic():
    key = os.urandom(32)
    try:
        mqtt.decode(key, b"\x00" * 128)
    except ValueError as e:
        assert "magic" in str(e)
    else:
        raise AssertionError("expected ValueError on bad magic")


def test_firmware_bundle_roundtrip():
    sk = firmware_pkg.generate_session_key()
    assert len(sk) == 32
    plaintext = b"PK\x03\x04" + b"X" * 1000
    ct = firmware_pkg.encrypt_firmware_bundle(plaintext, sk)
    assert len(ct) % 16 == 0
    assert len(ct) == (len(plaintext) + 15) // 16 * 16
    back = firmware_pkg.decrypt_firmware_bundle(ct, sk)
    assert back.startswith(plaintext)


def test_rsa_wrap_roundtrip():
    """RSA-OAEP-SHA1 wrap/unwrap using a fresh RSA-2048 keypair."""
    from Crypto.PublicKey import RSA
    key = RSA.generate(2048)
    pub_pem  = key.publickey().export_key()
    priv_pem = key.export_key()

    session_key = firmware_pkg.generate_session_key()
    wrapped = firmware_pkg.rsa_wrap_session_key(session_key, pub_pem)
    unwrapped = firmware_pkg.rsa_unwrap_session_key(wrapped, priv_pem)
    assert unwrapped == session_key
