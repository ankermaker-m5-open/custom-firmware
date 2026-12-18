"""Simple token-based auth for app endpoints.

Phase 0 (now): shared static token loaded from config, injected by clients
as `Authorization: Bearer <token>`.

Phase 1 (later): per-user accounts, OAuth2 / PKCE flow so iOS + linux can
sign in without a browser roundtrip. Phase 1 is wired through the same
dependency so route handlers don't change.
"""
from __future__ import annotations

from fastapi import Header, HTTPException, status

from ..config import settings


async def require_app_token(
    authorization: str | None = Header(default=None),
) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    token = authorization[len("Bearer "):]
    if token != settings.app_api_token:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "bad token")
