"""Authentication helper for RetailPulse Phase 2 (local dev mode + Supabase Auth).

Modes (``RP_AUTH_MODE``):
    * ``local``    (default): single-user local development / CI mode. Returns a
      synthetic local owner identity without requiring a Bearer token.
    * ``supabase``: verifies Bearer / session-cookie access tokens via Supabase Auth
      (``GET {SUPABASE_URL}/auth/v1/user``) using stdlib HTTP + short TTL cache,
      so no extra crypto/SDK packages are required in Vercel's slim bundle.
    * ``required``: alias of ``supabase`` for shared / hosted deployments; additionally
      requires ``SUPABASE_SERVICE_ROLE_KEY`` so RBAC lookups work.

Production safety: call :func:`validate_auth_config` at startup to fail fast if
a remote auth mode is missing required environment variables.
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

from . import db

ROLE_RANK: dict[str, int] = {"viewer": 1, "editor": 2, "admin": 3, "owner": 4}
AUTH_COOKIE_NAME = "sb-access-token"
REFRESH_COOKIE_NAME = "sb-refresh-token"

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


def auth_enabled() -> bool:
    """True when requests must be authenticated with Supabase tokens (``supabase`` / ``required``)."""
    return auth_mode() in ("supabase", "required")


def validate_auth_config() -> dict[str, Any]:
    """Check required env vars for the selected auth mode (raises RuntimeError if invalid)."""
    mode = auth_mode()
    if mode == "local":
        return {"mode": "local", "ok": True}
    if mode in ("supabase", "required"):
        needed = ["SUPABASE_URL", "SUPABASE_ANON_KEY"]
        if mode == "required":
            needed.append("SUPABASE_SERVICE_ROLE_KEY")
        missing = [name for name in needed if not (os.environ.get(name) or "").strip()]
        if missing:
            raise RuntimeError(f"RP_AUTH_MODE={mode} is missing required env vars: {', '.join(missing)}")
        return {"mode": mode, "ok": True}
    raise RuntimeError(f"Unsupported RP_AUTH_MODE={mode!r}. Use 'local', 'supabase' or 'required'.")


def _extract_bearer(request: Request) -> str | None:
    raw = request.headers.get("Authorization") or ""
    if raw.lower().startswith("bearer "):
        token = raw[7:].strip()
        return token or None
    cookie_tok = (request.cookies.get(AUTH_COOKIE_NAME) or "").strip()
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
    if mode not in ("supabase", "required"):
        raise HTTPException(status_code=500, detail=f"Unsupported RP_AUTH_MODE={mode!r}.")
    token = _extract_bearer(request)
    if not token:
        raise HTTPException(status_code=401, detail="Sign in required.")
    return verify_supabase_token(token)


def optional_user(request: Request) -> AuthUser | None:
    """Return the authenticated user when present, or ``None`` for anonymous demo access."""
    if auth_mode() == "local":
        return LOCAL_USER
    if not auth_enabled():
        return None
    token = _extract_bearer(request)
    if not token:
        return None
    try:
        return verify_supabase_token(token)
    except HTTPException:
        return None


def require_editor(request: Request) -> AuthUser:
    """Authenticated user who may create data (owns at least an ``editor`` role somewhere).

    Used for uploads / sample creation, which are not tied to an existing workspace yet.
    """
    user = require_user(request)
    if user.is_local or not auth_enabled():
        return user
    try:
        orgs = db.list_user_orgs(user.id)
        if not orgs:
            orgs = [db.ensure_personal_org(user.id, user.email)]
    except db.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    if not any(ROLE_RANK.get(str(o.get("role") or ""), 0) >= ROLE_RANK["editor"] for o in orgs):
        raise HTTPException(
            status_code=403,
            detail="This action requires the 'editor' role or higher in an organisation.",
        )
    return user


def supabase_auth_request(
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    bearer: str | None = None,
    timeout: float = 12.0,
) -> dict[str, Any]:
    """Call Supabase Auth REST API (``/auth/v1/*``) with the public anon key."""
    base_url = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    anon_key = (os.environ.get("SUPABASE_ANON_KEY") or "").strip()
    if not base_url or not anon_key:
        raise HTTPException(status_code=503, detail="Authentication provider is not configured.")
    headers = {"apikey": anon_key, "Accept": "application/json"}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{base_url}/auth/v1/{path.lstrip('/')}", data=data, method=method.upper(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read().decode("utf-8"))
            msg = err.get("error_description") or err.get("msg") or err.get("message") or "Authentication failed."
        except Exception:  # noqa: BLE001
            msg = "Authentication failed."
        status = exc.code
        # Supabase answers bad credentials / invalid refresh tokens with 400; present them as 401.
        if status in (400, 401, 422) and (path.startswith("token") or path.startswith("signup")):
            status = 401
        if not (400 <= status < 600):
            status = 400
        raise HTTPException(status_code=status, detail=str(msg)[:240]) from None
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="Authentication provider unreachable.") from None


def refresh_supabase_session(refresh_token: str) -> dict[str, Any]:
    """Exchange a refresh token for a fresh Supabase session (stdlib REST, anon key)."""
    token = str(refresh_token or "").strip()
    if not token:
        raise HTTPException(status_code=401, detail="No active session to refresh.")
    data = supabase_auth_request(
        "POST", "token?grant_type=refresh_token", body={"refresh_token": token},
    )
    if not isinstance(data, dict) or not data.get("access_token"):
        raise HTTPException(status_code=401, detail="Session could not be refreshed.")
    return data


def require_workspace_role(
    request: Request,
    workspace_id: str,
    min_role: str = "viewer",
    *,
    allow_demo_read: bool = True,
) -> tuple[AuthUser | None, str]:
    """Enforce RBAC for a workspace.

    * Read-only ``demo`` workspace stays publicly readable when ``allow_demo_read=True``
      and ``min_role == "viewer"``.
    * In ``local`` mode, returns ``(LOCAL_USER, "owner")``.
    * In ``supabase`` / ``required`` mode, verifies session token (401), checks membership
      (404 so cross-tenant workspace existence never leaks), and checks ``role >= min_role`` (403).
    """
    if workspace_id == "demo":
        if allow_demo_read and min_role == "viewer":
            return optional_user(request), "viewer"
        if auth_mode() == "local":
            return LOCAL_USER, "owner"
        raise HTTPException(status_code=403, detail="The built-in demo workspace is read-only.")
    if auth_mode() == "local":
        return LOCAL_USER, "owner"
    user = require_user(request)
    if min_role not in ROLE_RANK:
        raise HTTPException(status_code=500, detail=f"Invalid required role: {min_role}")
    try:
        org_id, role = db.get_workspace_org_role(workspace_id, user.id)
    except db.DatabaseError:
        raise HTTPException(status_code=503, detail="Workspace authorization store is unavailable.") from None
    if not org_id or not role:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    if ROLE_RANK.get(role, 0) < ROLE_RANK[min_role]:
        raise HTTPException(
            status_code=403,
            detail=f"This action requires the '{min_role}' role or higher (you have '{role}').",
        )
    return user, role
