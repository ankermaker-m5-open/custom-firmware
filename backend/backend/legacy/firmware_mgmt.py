"""Firmware package storage, discovery, and versioned dispatch per printer."""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class FirmwareBundle:
    """A pre-built, pre-encrypted OTA bundle sitting on disk ready to serve."""
    name: str                # file name on disk, e.g. "ANKER_5X_V3.3.20_3.2.2_mod2.zip"
    path: Path               # absolute path
    size: int                # bytes
    md5: str                 # md5 of the encrypted zip
    rom_version: str         # e.g. "V3.3.20_3.2.2"
    # The AES-256 session key (32B) that was used to encrypt this bundle.
    # The backend serves this per-request after RSA-OAEP wrapping with the
    # target printer's upgrade.pub.
    session_key: bytes


class FirmwareStore:
    """Very simple on-disk firmware store.

    Layout inside `firmware_dir`:
        <bundle-name>.zip         # AES-encrypted bundle, ready to download
        <bundle-name>.zip.meta    # text: one "key=value" per line
                                  #   version=V3.3.20_3.2.2
                                  #   session_key_hex=<64 hex chars>

    Future: swap for an index.json with multiple bundles, per-device targeting,
    rollout rules, etc.
    """

    def __init__(self, firmware_dir: Path):
        self.firmware_dir = firmware_dir
        self.firmware_dir.mkdir(parents=True, exist_ok=True)

    def list_bundles(self) -> list[FirmwareBundle]:
        out: list[FirmwareBundle] = []
        for zp in sorted(self.firmware_dir.glob("*.zip")):
            meta = zp.with_suffix(zp.suffix + ".meta")
            if not meta.exists():
                log.warning("skipping %s: no .meta", zp.name)
                continue
            kv = _load_meta(meta)
            try:
                sk = bytes.fromhex(kv["session_key_hex"])
                ver = kv["version"]
            except KeyError as e:
                log.warning("skipping %s: meta missing %s", zp.name, e)
                continue
            out.append(FirmwareBundle(
                name=zp.name,
                path=zp,
                size=zp.stat().st_size,
                md5=hashlib.md5(zp.read_bytes()).hexdigest(),
                rom_version=ver,
                session_key=sk,
            ))
        return out

    def find_by_version(self, rom_version: str) -> FirmwareBundle | None:
        return next((b for b in self.list_bundles() if b.rom_version == rom_version), None)


def _load_meta(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out
