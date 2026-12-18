"""Legacy Anker-shape support.

Everything in this package implements the Anker-shaped stack: the
printer speaks /v3/hub/* over HTTPS + /phone/maker/<SN>/notice over
MQTT, and apps speak Anker's command/notice wire formats.

All of it is gated behind `settings.legacy_mode`. When that flag is
false, nothing in this package is imported at startup and none of
these routes are mounted. See `docs/backend-reconciliation.md` and
`backend/main.py`.

Timeline:
- 0.x releases: LEGACY_MODE defaults to true (stock-shape printers
  keep working during transition).
- 1.0: LEGACY_MODE defaults to false (custom-firmware only).
- 2.0: this package is removed entirely.
"""
