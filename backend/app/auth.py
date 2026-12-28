"""Authentication helper for RetailPulse Phase 2 (local dev mode + Supabase Auth).

Modes (``RP_AUTH_MODE``):
    * ``local``    (default): single-user local development / CI mode. Returns a
      synthetic local owner identity without requiring a Bearer token.
    * ``supabase``: verifies Bearer access tokens via Supabase Auth
      (``GET {SUPABASE_URL}/auth/v1/user``) using stdlib HTTP + short TTL cache,
      so no extra crypto/SDK packages are required in Vercel's slim bundle.

Production safety: call :func:`validate_auth_config` at startup to fail fast if
``RP_AUTH_MODE=supabase`` is missing required environment variables.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, Request

_TOKEN_CACHE_TTL = 60.0  # seconds
_TOKEN_CACHE_MAX = 512
_cache_lock = threading.Lock()
_token_cache: dict[str, tuple[float, "AuthUser"]] = {}


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str | None
    role: str = "authenticated"
    is_local: bool = False


LOCAL_USER = AuthUser(id="local-owner", email="local@retailpulse.invalid", role="owner", is_local=True)


def auth_mode() -> str:
    return (os.environ.get("RP_AUTH_MODE") or "local").strip().lower()


def validate_auth_config() -> dict[str, Any]:
    """Check required env vars for the selected auth mode (raises RuntimeError if invalid)."""
    mode = auth_mode()
    if mode == "local":
        return {"mode": "local", "ok": True}
    if mode == "supabase":
        missing = [
            name for name in ("SUPABASE_URL", "SUPABASE_ANON_KEY")
            if not (os.environ.get(name) or "").strip()
        ]
        if missing:
            raise RuntimeError(f"RP_AUTH_MODE=supabase is missing required env vars: {', '.join(missing)}")
        return {"mode": "supabase", "ok": True}
    raise RuntimeError(f"Unsupported RP_AUTH_MODE={mode!r}. Use 'local' or 'supabase'.")


def _extract_bearer(request: Request) -> str | None:
    raw = request.headers.get("Authorization") or ""
    if raw.lower().startswith("bearer "):
        token = raw[7:].strip()
        return token or None
    cookie_tok = (request.cookies.get("sb-access-token") or "").strip()
    return cookie_tok or None


def verify_supabase_token(token: str, timeout: float = 8.0) -> AuthUser:
    """Validate a Supabase JWT via ``/auth/v1/user`` with short TTL caching."""
    now = time.monotonic()
    with _cache_lock:
        hit = _token_cache.get(token)
        if hit and hit[0] > now:
            return hit[1]

    base_url = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    anon_key = (os.environ.get("SUPABASE_ANON_KEY") or "").strip()
    if not base_url or not anon_key:
        raise HTTPException(status_code=503, detail="Authentication provider is not configured.")

    req = urllib.request.Request(
        f"{base_url}/auth/v1/user",
        method="GET",
        headers={"Authorization": f"Bearer {token}", "apikey": anon_key},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise HTTPException(status_code=401, detail="Invalid or expired session token.") from None
        raise HTTPException(status_code=503, detail="Could not verify session with authentication provider.") from None
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="Authentication provider unreachable.") from None

    uid = str(payload.get("id") or "").strip()
    if not uid:
        raise HTTPException(status_code=401, detail="Invalid authentication response.")
    user = AuthUser(id=uid, email=payload.get("email"), role=str(payload.get("role") or "authenticated"))
    with _cache_lock:
        if len(_token_cache) >= _TOKEN_CACHE_MAX:
            _token_cache.clear()
        _token_cache[token] = (now + _TOKEN_CACHE_TTL, user)
    return user


def clear_token_cache() -> None:
    with _cache_lock:
        _token_cache.clear()


def require_user(request: Request) -> AuthUser:
    """FastAPI dependency returning the authenticated user (or local synthetic user in dev)."""
    mode = auth_mode()
    if mode == "local":
        return LOCAL_USER
    if mode != "supabase":
        raise HTTPException(status_code=500, detail=f"Unsupported RP_AUTH_MODE={mode!r}.")
    token = _extract_bearer(request)
    if not token:
        raise HTTPException(status_code=401, detail="Sign in required (missing Bearer token).")
    return verify_supabase_token(token)


def optional_user(request: Request) -> AuthUser | None:
    """Return the authenticated user when present, or ``None`` for anonymous demo access."""
    if auth_mode() == "local":
        return LOCAL_USER
    token = _extract_bearer(request)
    if not token:
        return None
    try:
        return verify_supabase_token(token)
    except HTTPException:
        return None
