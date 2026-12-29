"""Minimal zero-SDK Supabase PostgREST helper for RetailPulse Phase 2.

Uses Python stdlib HTTP against ``{SUPABASE_URL}/rest/v1`` with the server-side
``SUPABASE_SERVICE_ROLE_KEY``. Never expose this key to the browser.

In ``RP_AUTH_MODE=local`` (default), RBAC helpers bypass remote DB lookups so
offline dev, demos and CI smoke tests work without any Supabase credentials.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any


class DatabaseError(RuntimeError):
    """Raised when a Supabase PostgREST call fails."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _configured() -> tuple[str, str] | None:
    url = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    key = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    if not url or not key:
        return None
    return url, key


def rest_request(
    method: str,
    path: str,
    *,
    params: dict[str, str] | None = None,
    body: Any = None,
    prefer: str | None = None,
    timeout: float = 10.0,
) -> Any:
    """Send a service-role request to Supabase PostgREST and decode JSON."""
    cfg = _configured()
    if cfg is None:
        raise DatabaseError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required for DB operations.")
    base_url, service_key = cfg
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    url = f"{base_url}/rest/v1/{path.lstrip('/')}{query}"
    headers = {
        "Authorization": f"Bearer {service_key}",
        "apikey": service_key,
        "Accept": "application/json",
    }
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if prefer:
        headers["Prefer"] = prefer
    req = urllib.request.Request(url, data=data, method=method.upper(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        raise DatabaseError(f"Supabase REST {method} {path} failed (HTTP {exc.code}): {detail}") from None
    except Exception as exc:  # noqa: BLE001
        raise DatabaseError(f"Supabase REST {method} {path} unreachable: {type(exc).__name__}") from None


def list_user_orgs(user_id: str) -> list[dict[str, Any]]:
    """Return organisations a user belongs to, including their role."""
    rows = rest_request(
        "GET",
        "memberships",
        params={
            "select": "role,org_id,organisations(id,name,slug,branding_json,created_at)",
            "user_id": f"eq.{user_id}",
        },
    ) or []
    out: list[dict[str, Any]] = []
    for row in rows:
        org = row.get("organisations") or {}
        if org:
            out.append({**org, "role": row.get("role")})
    return out


def get_workspace_org_role(workspace_id: str, user_id: str) -> tuple[str | None, str | None]:
    """Return ``(org_id, role)`` for ``user_id`` on ``workspace_id``, or ``(None, None)``."""
    ws_rows = rest_request(
        "GET",
        "workspaces",
        params={
            "select": "org_id",
            "id": f"eq.{workspace_id}",
            "deleted_at": "is.null",
            "limit": "1",
        },
    ) or []
    if not ws_rows:
        return None, None
    org_id = str(ws_rows[0].get("org_id") or "")
    if not org_id:
        return None, None
    mem_rows = rest_request(
        "GET",
        "memberships",
        params={
            "select": "role",
            "org_id": f"eq.{org_id}",
            "user_id": f"eq.{user_id}",
            "limit": "1",
        },
    ) or []
    if not mem_rows:
        return org_id, None
    return org_id, str(mem_rows[0].get("role") or "")


def ensure_personal_org(user_id: str, email: str | None = None) -> dict[str, Any]:
    """Return the user's first org, or create a personal org + owner membership."""
    existing = list_user_orgs(user_id)
    if existing:
        return existing[0]
    label = (email.split("@")[0] if email and "@" in email else "My Team")[:80]
    base_slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or "org"
    slug = f"{base_slug[:48]}-{user_id.replace('-', '')[:8]}"
    created = rest_request(
        "POST",
        "organisations",
        body={"name": f"{label}'s Workspace"[:120], "slug": slug, "created_by": user_id},
        prefer="return=representation",
    ) or []
    org = created[0] if isinstance(created, list) and created else created
    if not isinstance(org, dict) or not org.get("id"):
        raise DatabaseError("Supabase did not return the created organisation.")
    try:
        rest_request(
            "POST",
            "memberships",
            body={"org_id": org["id"], "user_id": user_id, "role": "owner", "invited_by": user_id},
            prefer="return=minimal",
        )
    except DatabaseError:
        # No cross-request transactions over PostgREST: best-effort rollback so a failed
        # membership insert does not leave an orphaned organisation behind.
        try:
            rest_request("DELETE", "organisations", params={"id": f"eq.{org['id']}"}, prefer="return=minimal")
        except DatabaseError:
            pass
        raise
    return {**org, "role": "owner"}


def register_workspace(
    *,
    org_id: str,
    workspace_id: str,
    name: str,
    kind: str,
    created_by: str | None = None,
    state: str = "queued",
    config_json: dict[str, Any] | None = None,
    mapping_json: dict[str, Any] | None = None,
    source_json: dict[str, Any] | None = None,
) -> None:
    """Upsert a workspace metadata row so RBAC lookups can resolve its organisation."""
    kind = kind if kind in ("uploaded", "sample", "connector") else "uploaded"
    allowed_states = {"draft", "queued", "running", "ready", "ready_with_warnings", "failed"}
    payload = {
        "id": workspace_id,
        "org_id": org_id,
        "name": (name or "Workspace").strip()[:120] or "Workspace",
        "kind": kind,
        "state": state if state in allowed_states else "queued",
        "config_json": config_json or {},
        "mapping_json": mapping_json or {},
        "source_json": source_json or {},
        "created_by": created_by,
        "updated_at": _now_iso(),
    }
    rest_request(
        "POST",
        "workspaces",
        params={"on_conflict": "id"},
        body=payload,
        prefer="resolution=merge-duplicates,return=minimal",
    )


def soft_delete_workspace(workspace_id: str) -> None:
    """Mark a workspace deleted so membership checks stop resolving it."""
    rest_request(
        "PATCH",
        "workspaces",
        params={"id": f"eq.{workspace_id}"},
        body={"deleted_at": _now_iso(), "updated_at": _now_iso()},
        prefer="return=minimal",
    )


def log_audit_event(
    org_id: str | None,
    actor_user_id: str | None,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Best-effort audit log write (never breaks the caller on transient failure)."""
    if _configured() is None:
        return
    try:
        rest_request(
            "POST",
            "audit_events",
            body={
                "org_id": org_id,
                "actor_user_id": actor_user_id,
                "action": action,
                "target_type": target_type,
                "target_id": target_id,
                "metadata_json": metadata or {},
            },
            prefer="return=minimal",
        )
    except DatabaseError:
        pass
