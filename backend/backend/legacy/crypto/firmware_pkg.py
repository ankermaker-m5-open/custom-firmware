"""OTA firmware package crypto.

From FINDINGS.md §4 + §5:

Package shape (what the printer downloads):
    AES-256-CBC(IV=0x00*16, key=session_key_32B) over the plaintext .zip.

Session key handoff:
    Backend generates a random 32-byte session_key per OTA push.
    Backend serves the ciphertext at a URL + includes `secret_key` (base64)
    in the ota_ask response.
    `secret_key` = RSA-OAEP-SHA1-encrypt(session_key_32B, device_upgrade_pubkey).

On the printer, upgrade_app calls `fetch_firmware`, RSA-decrypts the
secret_key with the device's own private key (`/usr/config/upgrade/
upgrade.key`), then AES-CBC-decrypts the payload with that 32-byte key
and a zero IV.

Our patched upgrade_app no longer verifies the PKCS1v15 signature of
`ota_update.in`, so we can skip signing. The AES + RSA wrap steps are
still required; this file produces both.
"""
from __future__ import annotations

import os
from pathlib import Path

from Crypto.Cipher import AES, PKCS1_OAEP
from Crypto.Hash import SHA1
from Crypto.PublicKey import RSA

AES_BLOCK = 16
AES_KEY_LEN = 32
ZERO_IV = b"\x00" * AES_BLOCK


def generate_session_key() -> bytes:
    """32 random bytes; the AES-256 key used for this OTA bundle."""
    return os.urandom(AES_KEY_LEN)


def encrypt_firmware_bundle(plaintext: bytes, session_key: bytes) -> bytes:
    """AES-256-CBC with IV = 16 zero bytes. Pad with zeros to 16B boundary.

    Anker does NOT appear to use PKCS7 on the firmware bundle itself;
    the printer knows the expected unpadded length from the ota_update.in
    manifest inside the bundle.
    """
    if len(session_key) != AES_KEY_LEN:
        raise ValueError(f"session key must be 32 bytes, got {len(session_key)}")
    pad = (-len(plaintext)) % AES_BLOCK
    data = plaintext + (b"\x00" * pad)
    return AES.new(session_key, AES.MODE_CBC, ZERO_IV).encrypt(data)


def decrypt_firmware_bundle(ciphertext: bytes, session_key: bytes) -> bytes:
    """Inverse of encrypt_firmware_bundle. Caller strips trailing zero padding
    using the known-good length from ota_update.in."""
    return AES.new(session_key, AES.MODE_CBC, ZERO_IV).decrypt(ciphertext)


def rsa_wrap_session_key(session_key: bytes, device_upgrade_pubkey_pem: bytes) -> bytes:
    """RSA-OAEP-SHA1 wrap of the 32B session key.

    `device_upgrade_pubkey_pem` is the PRINTER's `upgrade.pub` — the public
    half of the device-specific RSA keypair extracted from the config
    partition. Our backend must hold this for every printer it serves.
    """
    pub = RSA.import_key(device_upgrade_pubkey_pem)
    cipher = PKCS1_OAEP.new(pub, hashAlgo=SHA1)
    return cipher.encrypt(session_key)


def rsa_unwrap_session_key(wrapped: bytes, device_upgrade_privkey_pem: bytes) -> bytes:
    """Inverse — useful for tests only. The printer does this itself."""
    priv = RSA.import_key(device_upgrade_privkey_pem)
    cipher = PKCS1_OAEP.new(priv, hashAlgo=SHA1)
    return cipher.decrypt(wrapped)


def load_device_pubkey(printer_sn: str, keys_dir: Path) -> bytes:
    """Load the PEM-encoded upgrade.pub for a printer.

    Expected layout:
        <keys_dir>/<SN>/upgrade.pub
    """
    path = keys_dir / printer_sn / "upgrade.pub"
    if not path.is_file():
        raise FileNotFoundError(f"no upgrade.pub for printer {printer_sn} at {path}")
    return path.read_bytes()
