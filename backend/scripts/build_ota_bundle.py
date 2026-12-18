#!/usr/bin/env python3
"""Build a signed-looking OTA bundle from a plaintext .zip.

Our patched `upgrade_app` skips the PKCS1v15 signature verification on
`ota_update.in`, so we only need the AES layer: encrypt the entire .zip
with AES-256-CBC + zero IV using a random session key.

Outputs:
  <out_dir>/<name>.zip        — the encrypted bundle
  <out_dir>/<name>.zip.meta   — version + session_key_hex

The backend serves the encrypted bundle unchanged. When a printer asks,
the backend RSA-wraps the stored session key with that printer's
upgrade.pub and returns `secret_key` (base64) in the ota_ask response.

Usage:
  build_ota_bundle.py PLAINTEXT.zip --version V3.3.20_3.2.2mod \\
                      --out firmware_store [--name bundle.zip]
"""
import argparse
import os
import secrets
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.crypto import firmware_pkg


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("plaintext_zip", type=Path)
    ap.add_argument("--version", required=True, help="rom_version advertised to the printer")
    ap.add_argument("--out",     required=True, type=Path,
                    help="firmware_store directory to write into")
    ap.add_argument("--name",    default=None, help="output bundle filename")
    args = ap.parse_args()

    if not args.plaintext_zip.is_file():
        print(f"[err] no such file: {args.plaintext_zip}", file=sys.stderr)
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    name = args.name or args.plaintext_zip.name
    if not name.endswith(".zip"):
        name += ".zip"
    out_bundle = args.out / name
    out_meta   = out_bundle.with_suffix(out_bundle.suffix + ".meta")

    plaintext = args.plaintext_zip.read_bytes()
    session_key = firmware_pkg.generate_session_key()
    ciphertext  = firmware_pkg.encrypt_firmware_bundle(plaintext, session_key)

    out_bundle.write_bytes(ciphertext)
    out_meta.write_text(
        f"version={args.version}\n"
        f"session_key_hex={session_key.hex()}\n"
        f"original_size={len(plaintext)}\n"
    )
    print(f"[+] wrote bundle    : {out_bundle}  ({len(ciphertext)} bytes)")
    print(f"[+] wrote meta      : {out_meta}")
    print(f"[+] session key     : {session_key.hex()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
