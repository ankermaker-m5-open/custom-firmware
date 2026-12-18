"""Runtime configuration loaded from environment variables.

Precedence: process env > .env file > defaults.

The one load-bearing switch here is `LEGACY_MODE`. When true (the 0.x
default), the backend mounts the Anker-shape routers under
`backend/legacy/*` and starts the MQTT bridge. When false (the 1.0
default), only the new JSON-RPC hub + REST surface runs. See
`docs/backend-reconciliation.md`.
"""
from __future__ import annotations

import os
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # ---------- feature flags ----------

    # Mount the Anker-shape stack (legacy router + MQTT bridge).
    # Default true in 0.x releases. Flip to false once all printers on
    # this deployment run custom firmware.
    legacy_mode: bool = Field(default=True, description="Mount backend/legacy/* and the MQTT bridge.")

    # ---------- shared ----------

    # External URL the printer uses to reach this backend. Must be HTTPS
    # and must resolve from the printer's network. If using an IP, the
    # TLS cert's SAN must cover that IP. Defaults to M5_BACKEND_HOST.
    public_base_url: str = Field(
        default_factory=lambda: f"https://{os.environ.get('M5_BACKEND_HOST') or 'localhost:8443'}"
    )

    # API token for app clients. Rotate for production.
    app_api_token: str = Field(default="dev-token-change-me")

    # ---------- legacy-only (ignored when legacy_mode is false) ----------

    # Where Anker-shape firmware files live. Served via /firmware/<name>.zip
    # to stock printers.
    firmware_dir: Path = Path("firmware_store")

    # MQTT broker the legacy bridge subscribes to.
    mqtt_broker: str      = Field(default="127.0.0.1")
    mqtt_port: int        = 1883
    mqtt_use_tls: bool    = False
    mqtt_topic_prefix: str = "/"

    # Anker-shape advertised firmware version (only used by the legacy
    # OTA router when it has no bundles configured).
    advertised_firmware_version: str = "V3.3.20_3.2.2"


settings = Settings()
