"""OTA endpoints the printer hits.

Observed from `maker_app_sample` and `fetch_firmware.py`:

- GET /v3/hub/ota/get_rom_version  — the ask. Returns either "no update"
  (data = None, or code != 0) or an OtaData payload pointing at a
  download URL + an RSA-wrapped session key.
- (v2/ legacy path supported for older firmwares.)

- GET /firmware/<bundle-name>.zip — serves the encrypted bundle.
"""
from __future__ import annotations

import base64
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from ..config import settings
from .crypto import firmware_pkg
from .firmware_mgmt import FirmwareStore
from .models import OtaAskResp, OtaData

log = logging.getLogger(__name__)
router = APIRouter()

_store = FirmwareStore(settings.firmware_dir)
_device_keys_dir = Path("device_keys")


@router.get("/v3/hub/ota/get_rom_version", response_model=OtaAskResp)
@router.get("/v2/hub/ota/get_rom_version", response_model=OtaAskResp)
async def ota_ask(
    request: Request,
    sn: str = Query(..., description="printer serial number"),
    version: str = Query("", description="printer's current firmware version"),
):
    """OTA ask endpoint.

    Responds with the newest bundle whose rom_version != `version`. If we
    have nothing newer, return code=0, data=None (= "no update available").
    """
    log.info("ota_ask sn=%s current=%s", sn, version)

    bundle = _pick_bundle_for(sn, current_version=version)
    if bundle is None:
        return OtaAskResp(code=0, msg="no update", data=None)

    # Wrap the session key for this specific printer.
    try:
        pubkey_pem = firmware_pkg.load_device_pubkey(sn, _device_keys_dir)
    except FileNotFoundError:
        # Can't talk to this printer securely; back off rather than guess.
        log.warning("no upgrade.pub for %s; refusing OTA", sn)
        raise HTTPException(status_code=404, detail="device key not provisioned")

    wrapped = firmware_pkg.rsa_wrap_session_key(bundle.session_key, pubkey_pem)
    secret_key_b64 = base64.b64encode(wrapped).decode("ascii")

    data = OtaData(
        is_force_upgrade=0,
        rom_version=bundle.rom_version,
        download_url=f"{settings.public_base_url}/firmware/{bundle.name}",
        md5=bundle.md5,
        size=bundle.size,
        file_name=bundle.name,
        secret_key=secret_key_b64,
    )
    return OtaAskResp(code=0, msg="ok", data=data)


@router.get("/firmware/{name}")
async def firmware_download(name: str):
    """Serve the encrypted OTA bundle. Printer streams this into
    /usr/data/upgrade/<file>, then upgrade_app decrypts + flashes."""
    # Hard guard against path traversal.
    if "/" in name or ".." in name:
        raise HTTPException(status_code=400, detail="bad name")
    path = settings.firmware_dir / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(path, media_type="application/octet-stream", filename=name)


# ------------------------------------------------------------------
# Dispatch policy — swap for a DB-backed registry later.
# ------------------------------------------------------------------

def _pick_bundle_for(sn: str, current_version: str):
    """Pick a firmware bundle for this printer. Default policy:

    - If the backend has a bundle whose rom_version != the printer's
      current_version, offer it.
    - Otherwise, offer nothing.
    """
    bundles = _store.list_bundles()
    if not bundles:
        return None
    # Simplest: always offer the one that doesn't match current_version.
    newer = [b for b in bundles if b.rom_version != current_version]
    return newer[0] if newer else None
