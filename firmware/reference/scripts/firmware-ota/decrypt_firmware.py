#!/usr/bin/env python3
"""Decrypt the Anker M5 firmware package from the OTA server.

Pipeline (see FINDINGS.md §4-§5):
  1. The OTA response carries `full_package.secret_key`: base64 of a 128-byte
     blob = one RSA-1024 ciphertext.
  2. RSA-OAEP-SHA1 decrypt with $M5_UPGRADE_KEY
     (upgrade.key; its matching upgrade.pub lives in the config partition on
     the device's eMMC) -> 64-byte ASCII-hex string -> unhex() -> 32-byte
     AES key.
  3. AES-256-CBC decrypt the downloaded file with IV = 16 zero bytes. Result
     is a plain ZIP whose End-of-Central-Directory record is intact at the
     file's end. Bytes 0-15 of the plaintext are garbled (real IV unknown
     and not zero) but harmless: `zipfile` locates entries via the EOCD's
     central directory, not the first LFH.
  4. Extract entries and verify md5s from `ota_update.in`.

Usage:
    source ~/.m5-env && python3 decrypt_firmware.py

Reads $M5_FIRMWARE_DIR/encrypted, writes $M5_FIRMWARE_DIR/decrypted
(default ~/m5-firmware).
"""
import base64, hashlib, io, json, os, pathlib, re, sys, zipfile

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ROOT  = pathlib.Path(os.environ.get("M5_FIRMWARE_DIR", pathlib.Path.home() / "m5-firmware"))
ENCD  = ROOT / "encrypted"
DECD  = ROOT / "decrypted"
PRIV  = pathlib.Path(os.environ.get("M5_UPGRADE_KEY", pathlib.Path.home() / ".m5-secrets/upgrade.key"))
IV_ZERO = b"\x00" * 16


def unwrap_secret_key(secret_b64: str) -> bytes:
    """RSA-OAEP-SHA1 decrypt the server's `secret_key` field into 32 AES bytes."""
    priv = serialization.load_pem_private_key(PRIV.read_bytes(), password=None)
    pt = priv.decrypt(
        base64.b64decode(secret_b64),
        padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None),
    )
    if len(pt) == 64 and all(c in b"0123456789abcdefABCDEF" for c in pt):
        return bytes.fromhex(pt.decode("ascii"))
    if len(pt) == 32:
        return pt
    raise ValueError(f"unexpected plaintext length {len(pt)}")


def decrypt_blob(ct: bytes, key: bytes) -> bytes:
    dec = Cipher(algorithms.AES(key), modes.CBC(IV_ZERO)).decryptor()
    return dec.update(ct) + dec.finalize()


def main():
    resps = sorted(ENCD.glob("ota_response_*.json"))
    if not resps:
        sys.exit(f"no ota_response_*.json in {ENCD}; run fetch_ota_response.py first")
    resp = json.loads(resps[-1].read_text())
    pkg = resp["full_package"]
    print(f"[info] firmware {resp['rom_version_name']}  size={pkg['file_size']}  md5={pkg['file_md5']}")

    key = unwrap_secret_key(pkg["secret_key"])
    print("[info] unwrapped the AES-256 session key")

    url_name = pkg["file_path"].rsplit("/", 1)[-1]
    enc_path = ENCD / url_name
    data = enc_path.read_bytes()
    assert hashlib.md5(data).hexdigest() == pkg["file_md5"], "downloaded blob md5 mismatch"
    print(f"[info] ciphertext md5 matches server; decrypting {len(data)} bytes ...")

    pt = decrypt_blob(data, key)
    out_zip = DECD / "firmware_decrypted.zip"
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    out_zip.write_bytes(pt)
    print(f"[info] wrote {out_zip}")

    out_dir = DECD / "zip-contents"
    out_dir.mkdir(exist_ok=True)
    with zipfile.ZipFile(out_zip) as zf:
        print(f"[info] {len(zf.infolist())} entries")
        for info in zf.infolist():
            dst = out_dir / info.filename
            dst.parent.mkdir(parents=True, exist_ok=True)
            if info.filename.endswith("/"):
                dst.mkdir(exist_ok=True); continue
            dst.write_bytes(zf.read(info.filename))
    print(f"[info] extracted to {out_dir}")

    # Verify per-component md5s from ota_update.in files
    print("\n[verify]")
    ok = bad = 0
    for in_file in sorted(out_dir.rglob("ota_update.in")):
        text = in_file.read_text()
        blocks = re.findall(r"(?:^|\n\n)(.*?)(?=\n\n|\Z)", text, re.S)
        for block in blocks:
            name_m = re.search(r"img_name=(\S+)", block)
            md5_m  = re.search(r"img_md5=(\w+)", block)
            if not name_m or not md5_m: continue
            name, expect = name_m.group(1), md5_m.group(1)
            pieces = sorted(in_file.parent.glob(f"{name}.*"))
            chunks = [p for p in pieces if p.name.split(".")[-2].isdigit()]
            if chunks:
                buf = b"".join(c.read_bytes() for c in chunks)
            else:
                candidate = in_file.parent / name
                if not candidate.exists(): continue
                buf = candidate.read_bytes()
            actual = hashlib.md5(buf).hexdigest()
            tag = "OK " if actual == expect else "BAD"
            print(f"  {tag}  {in_file.parent.relative_to(out_dir)}/{name:28s} {actual}  expect {expect}")
            ok += (actual == expect); bad += (actual != expect)
    print(f"\n[done] {ok} match, {bad} mismatch")


if __name__ == "__main__":
    main()
