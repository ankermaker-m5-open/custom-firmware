#!/usr/bin/env python3
"""Generate an adb-format RSA 2048 key pair.

Writes:
  m5_adbkey      — PKCS#1 PEM private key (what goes in ~/.android/adbkey)
  m5_adbkey.pub  — adb-format public key (what goes in /adb_keys on the device)

Public key format (little-endian 32-bit words):
  struct { int32 len; uint32 n0inv; uint32 n[64]; uint32 rr[64]; int32 e; }
  base64-encoded, suffixed with ' <user>@<host>\\n'
"""
import base64, struct, sys
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

MODULUS_BITS = 2048
WORDS = MODULUS_BITS // 32  # 64

key = rsa.generate_private_key(public_exponent=65537, key_size=MODULUS_BITS)
priv_pem = key.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.TraditionalOpenSSL,  # PKCS#1
    encryption_algorithm=serialization.NoEncryption(),
)
pub = key.public_key().public_numbers()
n = pub.n
e = pub.e

# n0inv = (-n^-1) mod 2^32
n0 = n & 0xffffffff
# Compute modular inverse of n0 mod 2^32 using Hensel / extended Euclid
def modinv(a, m):
    g, x, _ = _egcd(a, m)
    if g != 1: raise ValueError
    return x % m
def _egcd(a, b):
    if b == 0: return (a, 1, 0)
    g, x, y = _egcd(b, a % b)
    return (g, y, x - (a // b) * y)
n0inv = (-modinv(n0, 1 << 32)) & 0xffffffff

# rr = (2^(32*WORDS))^2 mod n   (Montgomery R^2 mod n)
R = 1 << (32 * WORDS)
rr = (R * R) % n

n_words  = [(n  >> (32*i)) & 0xffffffff for i in range(WORDS)]
rr_words = [(rr >> (32*i)) & 0xffffffff for i in range(WORDS)]

blob = struct.pack('<I', WORDS) + struct.pack('<I', n0inv)
blob += struct.pack('<%dI' % WORDS, *n_words)
blob += struct.pack('<%dI' % WORDS, *rr_words)
blob += struct.pack('<I', e)
assert len(blob) == 524

tag = ' m5@right-to-repair\n'
pub_line = base64.b64encode(blob).decode('ascii') + tag

open('m5_adbkey', 'wb').write(priv_pem)
import os; os.chmod('m5_adbkey', 0o600)
open('m5_adbkey.pub', 'w').write(pub_line)

print("wrote m5_adbkey (PKCS#1 PEM, 0600) and m5_adbkey.pub (adb format)")
print("pub line is", len(pub_line.rstrip()), "chars")
