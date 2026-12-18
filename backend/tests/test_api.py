"""API smoke tests. Starts the full app in-process via TestClient.

Covers both LEGACY_MODE=true (default) and LEGACY_MODE=false.
"""
from __future__ import annotations

import importlib
import os

import pytest
from fastapi.testclient import TestClient

SN = os.environ.get("M5_PRINTER_SN") or "AK7EXAMPLE000001"
TOKEN = "dev-token-change-me"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _build_client(legacy_mode: bool) -> TestClient:
    """Rebuild the FastAPI app under a specific LEGACY_MODE value.

    Reloads the modules that read `settings` at import time so router
    mounting reflects the new value.
    """
    import backend.config
    backend.config.settings.legacy_mode = legacy_mode
    # Reload main so _build_app() runs again with the new flag.
    import backend.main
    importlib.reload(backend.main)
    return TestClient(backend.main.app)


@pytest.fixture
def legacy_client():
    return _build_client(legacy_mode=True)


@pytest.fixture
def modern_client():
    return _build_client(legacy_mode=False)


# ---------------- always-on surfaces ----------------

def test_healthz_legacy(legacy_client):
    r = legacy_client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["legacy_mode"] is True


def test_healthz_modern(modern_client):
    r = modern_client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["legacy_mode"] is False


def test_app_auth_required_both_modes(legacy_client, modern_client):
    for c in (legacy_client, modern_client):
        assert c.get("/api/v1/printers").status_code == 401
        assert c.get("/api/v1/printers", headers={"Authorization": "Bearer wrong"}).status_code == 403
        r = c.get("/api/v1/printers", headers=HEADERS)
        assert r.status_code == 200
        assert r.json() == []


# ---------------- legacy-only surfaces ----------------

def test_ota_ask_works_in_legacy(legacy_client):
    r = legacy_client.get(
        "/v3/hub/ota/get_rom_version",
        params={"sn": SN, "version": "V3.3.20_3.2.2"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    assert body["data"] is None


def test_ota_ask_404_in_modern(modern_client):
    r = modern_client.get(
        "/v3/hub/ota/get_rom_version",
        params={"sn": SN, "version": "V3.3.20_3.2.2"},
    )
    assert r.status_code == 404


def test_stub_works_in_legacy(legacy_client):
    r = legacy_client.post(
        "/v3/hub/query_device_info",
        json={"sn": SN},
    )
    assert r.status_code == 200
    assert r.json() == {"code": 0, "msg": "ok", "data": {}}


def test_stub_404_in_modern(modern_client):
    r = modern_client.post(
        "/v3/hub/query_device_info",
        json={"sn": SN},
    )
    assert r.status_code == 404


def test_legacy_firmware_list_works_in_legacy(legacy_client):
    r = legacy_client.get("/api/v1/firmware", headers=HEADERS)
    assert r.status_code == 200
    assert r.json() == []


def test_legacy_firmware_list_404_in_modern(modern_client):
    r = modern_client.get("/api/v1/firmware", headers=HEADERS)
    assert r.status_code == 404


# ---------------- state cache fed by legacy bridge ----------------

def test_state_cache_feeds_printers_endpoint(modern_client):
    """Prove that whichever source populates state.cache feeds /api/v1/printers."""
    from backend.state import cache
    from backend.models import PrinterStatus
    cache.clear()
    cache.put_status(PrinterStatus(sn="AK7TEST", online=True, nozzle_temp_c=215.0))
    try:
        r = modern_client.get("/api/v1/printers", headers=HEADERS)
        assert r.status_code == 200
        assert r.json() == [{
            "sn": "AK7TEST", "online": True,
            "firmware_version": None,
            "nozzle_temp_c": 215.0, "bed_temp_c": None,
            "job_state": None, "job_progress": None,
        }]
        r = modern_client.get("/api/v1/printers/AK7TEST", headers=HEADERS)
        assert r.status_code == 200
        assert r.json()["nozzle_temp_c"] == 215.0
    finally:
        cache.clear()
