"""/api/v1/firmware — list available bundles, upload new ones.

Future: trigger an OTA push by publishing a command on the printer's
`/device/maker/<SN>/command` topic telling it to re-ask for OTA.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile

from ..config import settings
from ..apps.auth import require_app_token
from .firmware_mgmt import FirmwareStore

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/firmware", dependencies=[Depends(require_app_token)])

_store = FirmwareStore(settings.firmware_dir)


@router.get("")
async def list_bundles():
    bundles = _store.list_bundles()
    return [
        {
            "name":       b.name,
            "size":       b.size,
            "md5":        b.md5,
            "version":    b.rom_version,
        }
        for b in bundles
    ]


@router.post("/upload")
async def upload_bundle(
    bundle: UploadFile,
    session_key_hex: str,
    version: str,
):
    """Upload a pre-encrypted bundle + its session key + version tag.

    Builders (local CI) call this after running the firmware-package build
    pipeline. The backend stores the file as-is; the meta file records the
    session key and advertised version.
    """
    if len(bytes.fromhex(session_key_hex)) != 32:
        raise HTTPException(400, "session_key_hex must be 32 bytes (64 hex chars)")
    if not bundle.filename:
        raise HTTPException(400, "missing filename")

    dest = settings.firmware_dir / Path(bundle.filename).name
    data = await bundle.read()
    dest.write_bytes(data)

    meta = dest.with_suffix(dest.suffix + ".meta")
    meta.write_text(f"version={version}\nsession_key_hex={session_key_hex}\n")

    return {
        "name":       dest.name,
        "size":       dest.stat().st_size,
        "md5":        hashlib.md5(data).hexdigest(),
        "version":    version,
    }
