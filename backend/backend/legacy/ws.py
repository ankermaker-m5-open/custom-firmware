"""WebSocket channel — pushes live printer events to app clients.

Clients connect to `/api/v1/ws` with their bearer token in the query:
    wss://backend/api/v1/ws?token=<app_api_token>

Backend forwards every decoded MQTT message it receives on
/phone/maker/<SN>/notice as a JSON event. Apps can also send
`{"type":"command","sn":"<SN>","payload":{...}}` to publish to the
printer (encoded + sent on /device/maker/<SN>/command).
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status

from ..config import settings
from .mqtt_bridge import bridge as mqtt_bridge

log = logging.getLogger(__name__)
router = APIRouter()


@router.websocket("/api/v1/ws")
async def ws_endpoint(
    ws: WebSocket,
    token: str = Query(default=""),
):
    if token != settings.app_api_token:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await ws.accept()
    client_id = id(ws)
    mqtt_bridge.register(client_id, ws)
    try:
        while True:
            msg = await ws.receive_text()
            try:
                evt = json.loads(msg)
            except Exception:
                await ws.send_json({"error": "bad json"})
                continue
            if evt.get("type") == "command":
                sn      = evt.get("sn")
                payload = evt.get("payload") or {}
                if not sn:
                    await ws.send_json({"error": "missing sn"})
                    continue
                await mqtt_bridge.send_command(sn, payload)
                await ws.send_json({"ok": True})
    except WebSocketDisconnect:
        pass
    finally:
        mqtt_bridge.unregister(client_id)
