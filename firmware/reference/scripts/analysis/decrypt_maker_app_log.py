#!/usr/bin/env python3
"""Decrypt a maker_app.log (or any elog-encrypted) file.

Discovered from libzzlog.so disassembly (2026-12-08):

  [0..8]        magic: ef5c 0001 0000 0100
  [8..264]      256-byte RSA-wrapped copy of the AES key (escrow)
  [264..]       ct_blocks: {8-byte header "f1c00000" + size_BE} + <size> bytes ciphertext
                each ct_block encrypts up to 71 bytes of log text via
                AES-128-CBC with PKCS5 padding.
                key = .log.key[0:16]   iv = .log.key[16:32]

Usage:
    decrypt_maker_app_log.py <logfile> <keyfile> [-o outfile]
"""
import argparse
import struct
import sys
from pathlib import Path
from Crypto.Cipher import AES

MAGIC = b"\xef\x5c\x00\x01\x00\x00\x01\x00"
HEADER_LEN = 8
RSA_BLOCK_LEN = 256
CT_HDR_MAGIC = b"\xf1\xc0\x00\x00"


def strip_pkcs5(pt: bytes) -> bytes:
    if not pt:
        return pt
    n = pt[-1]
    if 1 <= n <= 16 and pt[-n:] == bytes([n]) * n:
        return pt[:-n]
    return pt


def decrypt(logbytes: bytes, keybytes: bytes) -> bytes:
    if logbytes[:HEADER_LEN] != MAGIC:
        raise ValueError(f"bad magic: {logbytes[:HEADER_LEN].hex()} (expected {MAGIC.hex()})")
    if len(keybytes) != 32:
        raise ValueError(f"key is {len(keybytes)} bytes, expected 32")
    key = keybytes[:16]
    iv  = keybytes[16:32]

    out = bytearray()
    pos = HEADER_LEN + RSA_BLOCK_LEN  # 264
    rec = 0
    while pos < len(logbytes):
        if logbytes[pos:pos+4] != CT_HDR_MAGIC:
            break
        sz = struct.unpack(">I", logbytes[pos+4:pos+8])[0]
        ct = logbytes[pos+8 : pos+8+sz]
        if len(ct) < sz:
            break
        pt = AES.new(key, AES.MODE_CBC, iv).decrypt(ct)
        out += strip_pkcs5(pt)
        pos += 8 + sz
        rec += 1
    return bytes(out), rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logfile")
    ap.add_argument("keyfile")
    ap.add_argument("-o", "--out", default=None)
    args = ap.parse_args()

    log = Path(args.logfile).read_bytes()
    key = Path(args.keyfile).read_bytes()
    pt, nrec = decrypt(log, key)

    if args.out:
        Path(args.out).write_bytes(pt)
        print(f"[+] {nrec} records, {len(pt)} bytes plaintext → {args.out}", file=sys.stderr)
    else:
        sys.stdout.buffer.write(pt)
        print(f"\n[+] {nrec} records, {len(pt)} bytes plaintext", file=sys.stderr)


if __name__ == "__main__":
    main()
