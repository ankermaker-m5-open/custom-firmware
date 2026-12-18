"""/api/v1/printers — list + status for app clients.

Reads from the shared `backend.state.cache`. That cache is fed by
whichever data source is active:
- In legacy mode, by `backend.legacy.mqtt_bridge`.
- In non-legacy mode, by the new JSON-RPC hub (to be added in 19c).

If nothing has populated the cache yet, returns an empty list.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..models import PrinterStatus
from ..state import cache
from .auth import require_app_token

router = APIRouter(prefix="/api/v1/printers", dependencies=[Depends(require_app_token)])


@router.get("", response_model=list[PrinterStatus])
async def list_printers():
    return [cache.snapshot_for(sn) for sn in cache.known_sns()]


@router.get("/{sn}", response_model=PrinterStatus)
async def get_printer(sn: str):
    return cache.snapshot_for(sn)
