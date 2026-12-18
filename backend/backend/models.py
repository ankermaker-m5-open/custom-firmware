"""Core wire models (non-legacy).

Anker-shape types live in `backend/legacy/models.py` and are only
loaded when `settings.legacy_mode` is true.

Future: most new wire types will be generated from
`../firmware/api/jsonrpc.schema.json` into
`backend/hub/schema.py`. This file keeps only the few hand-maintained
types the REST surface needs.
"""
from __future__ import annotations

from pydantic import BaseModel


class PrinterStatus(BaseModel):
    """Live printer status exposed to apps via REST poll or WS push."""
    sn:               str
    online:           bool
    firmware_version: str | None = None
    nozzle_temp_c:    float | None = None
    bed_temp_c:       float | None = None
    job_state:        str | None = None       # idle | printing | paused | error
    job_progress:     float | None = None     # 0..1
