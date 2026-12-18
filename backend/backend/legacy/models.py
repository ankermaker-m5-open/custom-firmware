"""Anker-shape wire models.

Pulled out of `backend/models.py` as part of the legacy gating refactor
(19b). Imported only when `settings.legacy_mode` is true.

If you find yourself importing these from non-legacy code, that's a
sign the legacy gating is being violated. The new stack uses types
generated from `../firmware/api/jsonrpc.schema.json`.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class HubBaseReq(BaseModel):
    """Common envelope Anker uses for /v3/hub/* requests."""
    sn: str | None      = Field(default=None, description="printer serial number")
    did: str | None     = Field(default=None, description="DUID (USPRAKM-...)")
    version: str | None = Field(default=None, description="printer current fw version")
    model_config        = {"extra": "allow"}


class HubBaseResp(BaseModel):
    """Common envelope Anker returns. Code 0 = ok."""
    code: int = 0
    msg: str  = "ok"
    data: Any = None


class OtaData(BaseModel):
    """Body of the ota/get_rom_version response."""
    is_force_upgrade: int = 0
    rom_version:      str
    download_url:     str
    md5:              str
    size:             int
    file_name:        str
    secret_key:       str
    notice_desc:      str = ""
    notice_url:       str = ""


class OtaAskResp(BaseModel):
    code: int             = 0
    msg: str              = "ok"
    data: OtaData | None  = None


class AppCommand(BaseModel):
    """Generic command an app sends to a printer.

    Routed through MQTT to /device/maker/<SN>/command after encrypting.
    """
    sn:           str
    command_type: int
    params:       dict[str, Any] = {}
