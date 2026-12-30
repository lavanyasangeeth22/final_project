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


# ---------------------------------------------------------------------------
# Durable jobs + workspace/version state (Phase 2 M3)
# ---------------------------------------------------------------------------
_JOB_DB_FIELDS = (
    "id", "workspace_id", "kind", "version_tag", "state", "stage", "progress_pct",
    "message", "error_message", "github_run_id", "attempts", "max_attempts",
    "created_by", "queued_at", "started_at", "finished_at", "updated_at", "result_json",
)


def create_job_row(job: dict[str, Any], *, created_by: str | None = None) -> None:
    """Insert a queued job row mirroring the local job record."""
    now = _now_iso()
    payload = {
        "id": job["id"],
        "workspace_id": job["workspace_id"],
        "kind": "pipeline",
        "version_tag": job.get("version"),
        "state": "queued",
        "stage": job.get("stage") or "queued",
        "progress_pct": int(job.get("progress") or 0),
        "message": job.get("message"),
        "error_message": job.get("error"),
        "github_run_id": job.get("github_run_id"),
        "attempts": 0,
        "max_attempts": int(job.get("max_attempts") or 2),
        "created_by": created_by,
        "queued_at": job.get("created_at") or now,
        "started_at": None,
        "finished_at": None,
        "updated_at": now,
        "result_json": {},
    }
    rest_request("POST", "jobs", body=payload, prefer="return=minimal")


def get_job_row(job_id: str, workspace_id: str | None = None) -> dict[str, Any] | None:
    params: dict[str, str] = {"select": "*", "id": f"eq.{job_id}", "limit": "1"}
    if workspace_id:
        params["workspace_id"] = f"eq.{workspace_id}"
    rows = rest_request("GET", "jobs", params=params) or []
    return rows[0] if rows else None


def list_job_rows(workspace_id: str, limit: int = 10) -> list[dict[str, Any]]:
    rows = rest_request(
        "GET",
        "jobs",
        params={
            "select": "*",
            "workspace_id": f"eq.{workspace_id}",
            "order": "queued_at.desc",
            "limit": str(max(1, min(100, int(limit)))),
        },
    ) or []
    rows = sorted(rows, key=lambda r: (str(r.get("queued_at") or ""), str(r.get("id") or "")), reverse=True)
    return rows[:limit]


def list_job_rows_by_state(states: tuple[str, ...], limit: int = 100) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for state in states:
        rows = rest_request(
            "GET",
            "jobs",
            params={"select": "*", "state": f"eq.{state}", "limit": str(limit)},
        ) or []
        out.extend(rows)
    return out


def update_job_row(job_id: str, fields: dict[str, Any]) -> None:
    payload = {k: v for k, v in fields.items() if k in _JOB_DB_FIELDS or k in ("error_stage",)}
    payload["updated_at"] = _now_iso()
    rest_request("PATCH", "jobs", params={"id": f"eq.{job_id}"}, body=payload, prefer="return=minimal")


def update_workspace_row(workspace_id: str, fields: dict[str, Any]) -> None:
    allowed = {
        "name", "state", "kind", "config_json", "trained_config_json", "mapping_json",
        "source_json", "active_version_id", "deleted_at",
    }
    payload = {k: v for k, v in fields.items() if k in allowed}
    payload["updated_at"] = _now_iso()
    rest_request("PATCH", "workspaces", params={"id": f"eq.{workspace_id}"}, body=payload, prefer="return=minimal")


def upsert_workspace_version(
    *,
    workspace_id: str,
    version_tag: str,
    storage_prefix: str,
    manifest_json: dict[str, Any],
    counts_json: dict[str, Any] | None = None,
    windows_json: dict[str, Any] | None = None,
    quality_json: dict[str, Any] | None = None,
    categories_json: list[str] | None = None,
) -> dict[str, Any] | None:
    rows = rest_request(
        "POST",
        "workspace_versions",
        params={"on_conflict": "workspace_id,version_tag"},
        body={
            "workspace_id": workspace_id,
            "version_tag": version_tag,
            "storage_prefix": storage_prefix,
            "manifest_json": manifest_json or {},
            "counts_json": counts_json or {},
            "windows_json": windows_json or {},
            "quality_json": quality_json or {},
            "categories_json": categories_json or [],
        },
        prefer="resolution=merge-duplicates,return=representation",
    )
    if isinstance(rows, list) and rows:
        return rows[0]
    # Some PostgREST/fake variants return no representation on merge; read it back.
    found = rest_request(
        "GET",
        "workspace_versions",
        params={"select": "*", "workspace_id": f"eq.{workspace_id}", "version_tag": f"eq.{version_tag}", "limit": "1"},
    ) or []
    return found[0] if found else None


# ---------------------------------------------------------------------------
# Organisations, memberships & invitations (Phase 2 account management)
# ---------------------------------------------------------------------------
VALID_ORG_ROLES = ("viewer", "editor", "admin", "owner")
INVITABLE_ROLES = ("admin", "editor", "viewer")


def get_org(org_id: str) -> dict[str, Any] | None:
    rows = rest_request(
        "GET", "organisations", params={"select": "*", "id": f"eq.{org_id}", "limit": "1"},
    ) or []
    return rows[0] if rows else None


def get_membership(org_id: str, user_id: str) -> dict[str, Any] | None:
    rows = rest_request(
        "GET",
        "memberships",
        params={
            "select": "org_id,user_id,role,invited_by,created_at",
            "org_id": f"eq.{org_id}",
            "user_id": f"eq.{user_id}",
            "limit": "1",
        },
    ) or []
    return rows[0] if rows else None


def get_user_email(user_id: str) -> str | None:
    """Resolve a user's email through the Supabase Auth admin API (best effort)."""
    cfg = _configured()
    if cfg is None or not user_id:
        return None
    base_url, service_key = cfg
    req = urllib.request.Request(
        f"{base_url}/auth/v1/admin/users/{urllib.parse.quote(str(user_id), safe='')}",
        method="GET",
        headers={
            "Authorization": f"Bearer {service_key}",
            "apikey": service_key,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            payload = json.loads(resp.read().decode("utf-8") or "{}")
        return str(payload.get("email") or "") or None
    except Exception:  # noqa: BLE001 - member list still works without emails
        return None


def list_org_members(org_id: str) -> list[dict[str, Any]]:
    rows = rest_request(
        "GET",
        "memberships",
        params={
            "select": "user_id,role,invited_by,created_at",
            "org_id": f"eq.{org_id}",
            "order": "created_at.asc",
        },
    ) or []
    out: list[dict[str, Any]] = []
    for row in rows:
        uid = str(row.get("user_id") or "")
        out.append({
            "org_id": org_id,
            "user_id": uid,
            "role": str(row.get("role") or ""),
            "invited_by": row.get("invited_by"),
            "created_at": row.get("created_at"),
            "email": get_user_email(uid),
        })
    return out


def add_membership(org_id: str, user_id: str, role: str, invited_by: str | None = None) -> None:
    rest_request(
        "POST",
        "memberships",
        body={"org_id": org_id, "user_id": user_id, "role": role, "invited_by": invited_by},
        prefer="return=minimal",
    )


def update_membership_role(org_id: str, user_id: str, role: str) -> dict[str, Any]:
    rows = rest_request(
        "PATCH",
        "memberships",
        params={"org_id": f"eq.{org_id}", "user_id": f"eq.{user_id}"},
        body={"role": role},
        prefer="return=representation",
    )
    if not isinstance(rows, list) or not rows:
        raise DatabaseError("Membership not found.")
    return rows[0]


def remove_membership(org_id: str, user_id: str) -> None:
    rest_request(
        "DELETE",
        "memberships",
        params={"org_id": f"eq.{org_id}", "user_id": f"eq.{user_id}"},
        prefer="return=minimal",
    )


def create_org(name: str, slug: str, user_id: str) -> dict[str, Any]:
    """Create an organisation and make ``user_id`` its owner (rollback on failure)."""
    created = rest_request(
        "POST",
        "organisations",
        body={"name": name, "slug": slug, "created_by": user_id},
        prefer="return=representation",
    ) or []
    org = created[0] if isinstance(created, list) and created else created
    if not isinstance(org, dict) or not org.get("id"):
        raise DatabaseError("Supabase did not return the created organisation.")
    try:
        add_membership(str(org["id"]), user_id, "owner", invited_by=user_id)
    except DatabaseError:
        try:
            rest_request("DELETE", "organisations", params={"id": f"eq.{org['id']}"}, prefer="return=minimal")
        except DatabaseError:
            pass
        raise
    return {**org, "role": "owner"}


def update_org(org_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    allowed = {"name", "slug", "branding_json"}
    payload = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not payload:
        raise DatabaseError("Nothing to update.")
    payload["updated_at"] = _now_iso()
    rows = rest_request(
        "PATCH",
        "organisations",
        params={"id": f"eq.{org_id}"},
        body=payload,
        prefer="return=representation",
    )
    if not isinstance(rows, list) or not rows:
        raise DatabaseError("Organisation not found.")
    return rows[0]


def transfer_ownership(org_id: str, from_user_id: str, to_user_id: str) -> str:
    """Promote ``to_user_id`` to owner and demote the caller to admin.

    PostgREST has no cross-request transactions, so if the demotion fails the promotion is
    rolled back to the target's previous role.
    """
    target = get_membership(org_id, to_user_id)
    if not target:
        raise DatabaseError("Member not found.")
    previous_role = str(target.get("role") or "viewer")
    update_membership_role(org_id, to_user_id, "owner")
    try:
        update_membership_role(org_id, from_user_id, "admin")
    except DatabaseError:
        try:
            update_membership_role(org_id, to_user_id, previous_role)
        except DatabaseError:
            pass
        raise
    return previous_role


def create_invitation(
    org_id: str,
    email: str,
    role: str,
    token_hash: str,
    expires_at: str,
    created_by: str | None,
) -> dict[str, Any]:
    rows = rest_request(
        "POST",
        "invitations",
        body={
            "org_id": org_id,
            "email": email,
            "role": role,
            "token_hash": token_hash,
            "expires_at": expires_at,
            "created_by": created_by,
        },
        prefer="return=representation",
    ) or []
    if isinstance(rows, list) and rows:
        return rows[0]
    if isinstance(rows, dict) and rows.get("id"):
        return rows
    raise DatabaseError("Supabase did not return the created invitation.")


def list_pending_invitations(org_id: str) -> list[dict[str, Any]]:
    return rest_request(
        "GET",
        "invitations",
        params={
            "select": "id,org_id,email,role,expires_at,accepted_at,created_by,created_at",
            "org_id": f"eq.{org_id}",
            "accepted_at": "is.null",
            "order": "created_at.desc",
        },
    ) or []


def get_invitation(org_id: str, invite_id: str) -> dict[str, Any] | None:
    rows = rest_request(
        "GET",
        "invitations",
        params={"select": "*", "id": f"eq.{invite_id}", "org_id": f"eq.{org_id}", "limit": "1"},
    ) or []
    return rows[0] if rows else None


def get_invitation_by_token_hash(token_hash: str) -> dict[str, Any] | None:
    rows = rest_request(
        "GET",
        "invitations",
        params={"select": "*", "token_hash": f"eq.{token_hash}", "limit": "1"},
    ) or []
    return rows[0] if rows else None


def mark_invitation_accepted(invite_id: str) -> None:
    rest_request(
        "PATCH",
        "invitations",
        params={"id": f"eq.{invite_id}"},
        body={"accepted_at": _now_iso()},
        prefer="return=minimal",
    )


def delete_invitation(org_id: str, invite_id: str) -> None:
    rest_request(
        "DELETE",
        "invitations",
        params={"id": f"eq.{invite_id}", "org_id": f"eq.{org_id}"},
        prefer="return=minimal",
    )


def check_db_ready() -> bool:
    rest_request("GET", "organisations", params={"select": "id", "limit": "1"})
    return True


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
