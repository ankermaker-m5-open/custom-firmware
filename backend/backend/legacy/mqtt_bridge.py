"""MQTT bridge — Anker-shape wire codec + WebSocket fan-out.

Legacy. Only loaded when `settings.legacy_mode` is true.

- Subscribes to the broker on backend startup.
- Decodes every PUBLISH on `/phone/maker/<SN>/notice` using the MQTT codec.
- Fans out each decoded event to every connected legacy WebSocket client.
- Writes per-SN state into the shared `backend.state.cache` so the REST
  surface (`/api/v1/printers`) can read it regardless of which backend
  data source is active.

Printer AES keys are needed to decode; expected under
`device_keys/<SN>/aes_key.hex` (a 64-hex-char file).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid as uuid_mod
from pathlib import Path
from typing import Any

from fastapi import WebSocket
import paho.mqtt.client as mqtt

from ..config import settings
from ..state import cache as state_cache
from .crypto import mqtt as mqtt_codec

log = logging.getLogger(__name__)

NOTICE_RE = re.compile(r"^/phone/maker/([A-Z0-9]+)/notice$")
COMMAND_T = "/device/maker/{sn}/command"


def _update_cache_from_notice(sn: str, body: Any) -> None:
    """Translate Anker commandType ints into fields on the shared cache."""
    state_cache.mark_online(sn)
    if not isinstance(body, list):
        return
    for item in body:
        if not isinstance(item, dict):
            continue
        ct = item.get("commandType")
        if ct == 1003:                              # hotend temp (0.01 C)
            v = item.get("currentTemp")
            if isinstance(v, (int, float)):
                state_cache.update(sn, nozzle_temp_c=v / 100.0)
        elif ct == 1004:                            # bed temp (0.01 C)
            v = item.get("currentTemp")
            if isinstance(v, (int, float)):
                state_cache.update(sn, bed_temp_c=v / 100.0)
        elif ct == 1081:                            # job progress
            v = item.get("progress")
            if isinstance(v, (int, float)):
                state_cache.update(sn, job_progress=(v / 100.0 if v > 1 else v))


class _Bridge:
    """Background MQTT subscriber + WebSocket fan-out. Singleton."""

    def __init__(self) -> None:
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        self._listeners: dict[int, WebSocket] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._device_keys_dir = Path("device_keys")

    # ---- lifecycle ----

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        if settings.mqtt_use_tls:
            self._client.tls_set()
        self._client.connect(settings.mqtt_broker, settings.mqtt_port, keepalive=60)
        self._client.loop_start()
        log.info("mqtt bridge connecting to %s:%d", settings.mqtt_broker, settings.mqtt_port)

    def stop(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    # ---- WS registry ----

    def register(self, cid: int, ws: WebSocket) -> None:
        self._listeners[cid] = ws

    def unregister(self, cid: int) -> None:
        self._listeners.pop(cid, None)

    # ---- MQTT callbacks ----

    def _on_connect(self, client, userdata, flags, rc, props=None):
        log.info("mqtt connected rc=%s; subscribing to /phone/maker/+/notice", rc)
        client.subscribe("/phone/maker/+/notice", qos=0)

    def _on_message(self, client, userdata, msg):
        m = NOTICE_RE.match(msg.topic)
        if not m:
            return
        sn = m.group(1)
        key = self._load_aes_key(sn)
        if key is None:
            log.debug("no aes key for %s; skipping decode", sn)
            return
        try:
            decoded = mqtt_codec.decode(key, msg.payload)
        except Exception as e:
            log.warning("decode fail for %s: %s", sn, e)
            return
        _update_cache_from_notice(sn, decoded.get("body"))
        if self._loop:
            asyncio.run_coroutine_threadsafe(self._fanout(sn, decoded), self._loop)

    # ---- helpers ----

    def _load_aes_key(self, sn: str) -> bytes | None:
        path = self._device_keys_dir / sn / "aes_key.hex"
        if not path.is_file():
            return None
        try:
            return bytes.fromhex(path.read_text().strip())
        except Exception:
            return None

    async def _fanout(self, sn: str, decoded: dict[str, Any]) -> None:
        dead: list[int] = []
        for cid, ws in self._listeners.items():
            try:
                await ws.send_json({"type": "notice", "sn": sn, **decoded})
            except Exception:
                dead.append(cid)
        for cid in dead:
            self._listeners.pop(cid, None)

    async def send_command(self, sn: str, payload: dict | list) -> None:
        key = self._load_aes_key(sn)
        if key is None:
            raise RuntimeError(f"no aes key for {sn}")
        wire = mqtt_codec.encode(
            key,
            str(uuid_mod.uuid4()),
            int(time.time()),
            int(time.time_ns() & 0xFFFFFFFFFFFFFFFF),
            payload,
        )
        self._client.publish(COMMAND_T.format(sn=sn), wire, qos=0)


bridge = _Bridge()
