"""FastAPI app entry — mounts routers based on `settings.legacy_mode`.

Non-legacy (future-default):
  /healthz
  /api/v1/printers        (reads from the shared state cache)
  /api/v1/agent           (added in 19c — JSON-RPC hub for custom firmware)
  /api/v1/app             (added in 19c — JSON-RPC surface for apps)
  /api/v1/camera/...      (added in 19d)
  /api/v1/jobs/...        (added in 19d)
  /api/v1/ota/...         (added in 19d)

Legacy adds:
  /v3/hub/*               (Anker OTA + stubs)
  /v2/hub/*               (Anker OTA alias)
  /firmware/<name>.zip    (Anker encrypted bundle download)
  /api/v1/firmware        (Anker-shape bundle upload/list)
  /api/v1/ws              (Anker-shape decoded-MQTT fan-out)
  MQTT bridge lifespan hook

See `docs/backend-reconciliation.md`.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .apps import printers as apps_printers
from .config import settings

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger(__name__)


def _build_app() -> FastAPI:
    """Build the FastAPI app with routers mounted per current settings.

    Factored out so tests can rebuild with overridden settings (e.g.
    LEGACY_MODE=false).
    """
    legacy_bridge = None
    if settings.legacy_mode:
        # Imports deferred so non-legacy mode never touches paho-mqtt etc.
        from .legacy import mqtt_bridge as legacy_mqtt_bridge
        legacy_bridge = legacy_mqtt_bridge.bridge

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if legacy_bridge is not None:
            try:
                legacy_bridge.start(asyncio.get_event_loop())
            except Exception as e:
                # MQTT broker unavailable is survivable; log + continue.
                log.warning("legacy mqtt bridge failed to start: %s", e)
        yield
        if legacy_bridge is not None:
            try:
                legacy_bridge.stop()
            except Exception:
                pass

    app = FastAPI(
        title="AnkerMake M5 Backend (custom)",
        version="0.1.0",
        description=(
            "Right-to-repair cloud replacement. "
            f"LEGACY_MODE={'on' if settings.legacy_mode else 'off'}."
        ),
        lifespan=lifespan,
    )

    # Always mounted
    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "legacy_mode": settings.legacy_mode}

    app.include_router(apps_printers.router, tags=["app"])

    # Legacy-only
    if settings.legacy_mode:
        from .legacy import printer_ota   as legacy_printer_ota
        from .legacy import printer_stubs as legacy_printer_stubs
        from .legacy import firmware_api  as legacy_firmware_api
        from .legacy import ws            as legacy_ws
        app.include_router(legacy_printer_ota.router,   tags=["legacy:printer:ota"])
        app.include_router(legacy_printer_stubs.router, tags=["legacy:printer:stubs"])
        app.include_router(legacy_firmware_api.router,  tags=["legacy:app:firmware"])
        app.include_router(legacy_ws.router,            tags=["legacy:app:ws"])

    return app


app = _build_app()
