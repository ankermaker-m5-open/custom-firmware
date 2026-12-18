"""Shared per-SN state cache.

Fed by:
  - `backend/legacy/mqtt_bridge.py` when `settings.legacy_mode` is true
  - the new JSON-RPC hub module (19c) when it exists

Consumed by:
  - `backend/apps/printers.py` REST handlers

Having a single cache here decouples the REST surface from whichever
backend data source happens to be active. Apps call `cache.snapshot_for(sn)`
and get a `PrinterStatus` either way.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock

from .models import PrinterStatus


@dataclass
class _Snapshot:
    sn: str
    online: bool = False
    firmware_version: str | None = None
    nozzle_temp_c: float | None = None
    bed_temp_c: float | None = None
    job_state: str | None = None
    job_progress: float | None = None


class PrinterCache:
    """In-memory per-printer state. Thread-safe. Not persisted."""

    def __init__(self) -> None:
        self._snapshots: dict[str, _Snapshot] = {}
        self._lock = Lock()

    def put_status(self, status: PrinterStatus) -> None:
        with self._lock:
            self._snapshots[status.sn] = _Snapshot(
                sn=status.sn,
                online=status.online,
                firmware_version=status.firmware_version,
                nozzle_temp_c=status.nozzle_temp_c,
                bed_temp_c=status.bed_temp_c,
                job_state=status.job_state,
                job_progress=status.job_progress,
            )

    def mark_online(self, sn: str) -> _Snapshot:
        with self._lock:
            snap = self._snapshots.setdefault(sn, _Snapshot(sn=sn))
            snap.online = True
            return snap

    def update(self, sn: str, **fields) -> _Snapshot:
        with self._lock:
            snap = self._snapshots.setdefault(sn, _Snapshot(sn=sn))
            for k, v in fields.items():
                setattr(snap, k, v)
            return snap

    def known_sns(self) -> list[str]:
        with self._lock:
            return sorted(self._snapshots.keys())

    def snapshot_for(self, sn: str) -> PrinterStatus:
        with self._lock:
            snap = self._snapshots.get(sn) or _Snapshot(sn=sn)
            return PrinterStatus(
                sn=snap.sn,
                online=snap.online,
                firmware_version=snap.firmware_version,
                nozzle_temp_c=snap.nozzle_temp_c,
                bed_temp_c=snap.bed_temp_c,
                job_state=snap.job_state,
                job_progress=snap.job_progress,
            )

    def clear(self) -> None:
        """Test helper — reset state between runs."""
        with self._lock:
            self._snapshots.clear()


cache = PrinterCache()
