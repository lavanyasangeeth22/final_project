"""Phase 2 M2 backend tests: Supabase auth proxy, org/workspace RBAC matrix and DB helpers.

No network is used: a small in-memory fake implements the handful of Supabase Auth and
PostgREST endpoints the backend calls. Every test forces ``RP_AUTH_MODE=supabase`` (or
``required``) and clears the auth token cache; local-mode behaviour is covered by the
Phase 1 test modules and remains untouched.
"""
from __future__ import annotations

import io
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid

import pytest
from fastapi.testclient import TestClient

import app.auth as auth
import app.db as db
import app.main as main
import app.uploads as upload_mod
import app.workspaces as ws


# ---------------------------------------------------------------------------
# Fake Supabase (Auth + PostgREST)
# ---------------------------------------------------------------------------
class FakeResp:
    def __init__(self, body: bytes = b"", status: int = 200):
        self._body = body
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeSupabase:
    def __init__(self) -> None:
        self.users: dict[str, dict] = {}
        self.tokens: dict[str, dict] = {}
        self.tables: dict[str, list[dict]] = {
            "organisations": [], "memberships": [], "invitations": [], "workspaces": [],
            "audit_events": [], "jobs": [], "workspace_versions": [],
        }
        self.storage: dict[str, dict[str, bytes]] = {}
        self.refresh_tokens: dict[str, str] = {}
        self.recovery_hashes: dict[str, str] = {}
        self.pkce_codes: dict[str, str] = {}
        self.auth_events: list[tuple] = []
        self.calls: list[tuple] = []
        self.fail_membership_insert = False
        self.fail_all_db = False
        self.fail_storage = False
        self.auth_logouts: list[str] = []

    # -- seeding helpers -----------------------------------------------------
    def add_user(self, email: str, password: str, user_id: str) -> dict:
        user = {"id": user_id, "email": email, "password": password, "role": "authenticated"}
        self.users[email] = user
        return user

    def add_org(self, org_id: str, name: str = "Org", slug: str | None = None) -> dict:
        org = {"id": org_id, "name": name, "slug": slug or org_id, "branding_json": {}, "created_at": "2026-01-01T00:00:00Z"}
        self.tables["organisations"].append(org)
        return org

    def add_membership(self, org_id: str, user_id: str, role: str) -> None:
        self.tables["memberships"].append({"org_id": org_id, "user_id": user_id, "role": role})

    def add_workspace_row(self, ws_id: str, org_id: str, name: str = "WS", kind: str = "uploaded") -> None:
        self.tables["workspaces"].append({
            "id": ws_id, "org_id": org_id, "name": name, "kind": kind, "state": "queued",
            "deleted_at": None, "config_json": {}, "mapping_json": {}, "source_json": {},
        })

    def token_for(self, user_id: str) -> str:
        tok = f"tok-{user_id}-{len(self.tokens) + 1}"
        email = next((u["email"] for u in self.users.values() if u["id"] == user_id), None)
        self.tokens[tok] = {"id": user_id, "email": email, "role": "authenticated"}
        self.refresh_tokens[f"rtok-{tok}"] = user_id
        return tok

    def refresh_for(self, access_token: str) -> str:
        return f"rtok-{access_token}"

    def storage_put(self, bucket: str, key: str, data: bytes) -> None:
        self.storage.setdefault(bucket, {})[key] = data

    def storage_keys(self, bucket: str) -> list[str]:
        return sorted(self.storage.get(bucket, {}).keys())

    def bearer(self, user_id: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token_for(user_id)}"}

    def workspace_row(self, ws_id: str) -> dict | None:
        return next((w for w in self.tables["workspaces"] if w["id"] == ws_id), None)

    def events(self, action: str) -> list[dict]:
        return [e for e in self.tables["audit_events"] if e.get("action") == action]

    # -- fake HTTP -----------------------------------------------------------
    def _error(self, url: str, code: int, payload: dict | None = None) -> urllib.error.HTTPError:
        body = json.dumps(payload or {}).encode("utf-8")
        return urllib.error.HTTPError(url, code, "Error", {}, io.BytesIO(body))

    def urlopen(self, req, timeout=0):
        method = req.get_method()
        parts = urllib.parse.urlsplit(req.full_url)
        path = parts.path
        params = {k: v[-1] for k, v in urllib.parse.parse_qs(parts.query, keep_blank_values=True).items()}
        # urllib stores header names capitalised in a plain dict; read them case-insensitively
        # because auth/REST requests are always JSON while storage uploads may be binary.
        headers = {str(k).lower(): str(v) for k, v in req.header_items()}
        ctype = headers.get("content-type", "").lower()
        is_json_body = path.startswith("/rest/v1/") or path.startswith("/auth/v1/") or "json" in ctype
        body = None
        if req.data and is_json_body:
            try:
                body = json.loads(req.data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                body = None
        prefer = headers.get("prefer", "")
        self.calls.append((method, path, params, body))

        if path.startswith("/auth/v1/"):
            return self._auth(method, path, req, body, params)
        if path.startswith("/rest/v1/"):
            if self.fail_all_db:
                raise urllib.error.URLError("db down")
            return self._rest(method, path[len("/rest/v1/"):], params, body, prefer)
        if path.startswith("/storage/v1/"):
            if self.fail_storage:
                raise urllib.error.URLError("storage down")
            return self._storage(method, path, req, body)
        raise self._error(req.full_url, 404, {"message": "not found"})

    def _auth(self, method: str, path: str, req, body, params: dict | None = None):
        params = params or {}
        self.auth_events.append((method, path, params, body))
        if path == "/auth/v1/token" and method == "POST":
            grant = params.get("grant_type", "password")
            if grant == "refresh_token":
                uid = self.refresh_tokens.get((body or {}).get("refresh_token", ""))
                user = next((u for u in self.users.values() if u["id"] == uid), None)
                if not user:
                    raise self._error(req.full_url, 400, {"error_description": "Invalid Refresh Token"})
                tok = self.token_for(uid)
                return FakeResp(json.dumps({
                    "access_token": tok, "refresh_token": self.refresh_for(tok), "expires_in": 3600,
                    "user": {"id": uid, "email": user["email"], "role": "authenticated"},
                }).encode())
            if grant == "pkce":
                uid = self.pkce_codes.get((body or {}).get("auth_code", ""))
                user = next((u for u in self.users.values() if u["id"] == uid), None)
                if not user:
                    raise self._error(req.full_url, 400, {"error_description": "invalid flow state"})
                tok = self.token_for(uid)
                return FakeResp(json.dumps({
                    "access_token": tok, "refresh_token": self.refresh_for(tok), "expires_in": 3600,
                    "user": {"id": uid, "email": user["email"], "role": "authenticated"},
                }).encode())
            user = self.users.get((body or {}).get("email", ""))
            if not user or user["password"] != (body or {}).get("password"):
                raise self._error(req.full_url, 400, {"error_description": "Invalid login credentials"})
            tok = self.token_for(user["id"])
            return FakeResp(json.dumps({
                "access_token": tok, "refresh_token": self.refresh_for(tok), "expires_in": 3600,
                "user": {"id": user["id"], "email": user["email"], "role": "authenticated"},
            }).encode())
        if path == "/auth/v1/signup" and method == "POST":
            email = (body or {}).get("email", "")
            if email.startswith("pending"):
                return FakeResp(json.dumps({"user": {"email": email}}).encode())
            uid = f"user-{uuid.uuid4().hex[:6]}"
            self.add_user(email, (body or {}).get("password", ""), uid)
            tok = self.token_for(uid)
            return FakeResp(json.dumps({
                "access_token": tok, "refresh_token": self.refresh_for(tok), "expires_in": 3600,
                "user": {"id": uid, "email": email, "role": "authenticated"},
            }).encode())
        if path == "/auth/v1/user" and method == "GET":
            raw = {str(k).lower(): str(v) for k, v in req.header_items()}.get("authorization", "")
            tok = raw[7:].strip() if raw.lower().startswith("bearer ") else ""
            user = self.tokens.get(tok)
            if not user:
                raise self._error(req.full_url, 401, {"message": "invalid jwt"})
            return FakeResp(json.dumps(user).encode())
        if path == "/auth/v1/user" and method == "PUT":
            raw = {str(k).lower(): str(v) for k, v in req.header_items()}.get("authorization", "")
            tok = raw[7:].strip() if raw.lower().startswith("bearer ") else ""
            token_user = self.tokens.get(tok)
            if not token_user:
                raise self._error(req.full_url, 401, {"message": "invalid jwt"})
            stored = next((u for u in self.users.values() if u["id"] == token_user["id"]), None)
            if not stored:
                raise self._error(req.full_url, 404, {"message": "user not found"})
            if (body or {}).get("password"):
                stored["password"] = body["password"]
            return FakeResp(json.dumps({"id": stored["id"], "email": stored["email"], "role": "authenticated"}).encode())
        if path == "/auth/v1/logout" and method == "POST":
            raw = {str(k).lower(): str(v) for k, v in req.header_items()}.get("authorization", "")
            self.auth_logouts.append(raw[7:].strip() if raw.lower().startswith("bearer ") else "")
            return FakeResp(b"")
        if path.startswith("/auth/v1/admin/users/") and method == "GET":
            uid = urllib.parse.unquote(path[len("/auth/v1/admin/users/"):])
            user = next((u for u in self.users.values() if u["id"] == uid), None)
            if not user:
                raise self._error(req.full_url, 404, {"message": "User not found"})
            return FakeResp(json.dumps({"id": user["id"], "email": user["email"], "role": "authenticated"}).encode())
        if path == "/auth/v1/recover" and method == "POST":
            return FakeResp(b"{}")
        if path == "/auth/v1/resend" and method == "POST":
            return FakeResp(b"{}")
        if path == "/auth/v1/verify" and method == "POST":
            uid = self.recovery_hashes.get((body or {}).get("token_hash", ""))
            user = next((u for u in self.users.values() if u["id"] == uid), None)
            if not user:
                raise self._error(req.full_url, 400, {"error_description": "invalid token"})
            tok = self.token_for(uid)
            return FakeResp(json.dumps({
                "access_token": tok, "refresh_token": self.refresh_for(tok), "expires_in": 3600,
                "user": {"id": uid, "email": user["email"], "role": "authenticated"},
            }).encode())
        raise self._error(req.full_url, 404, {"message": "unknown auth route"})

    # -- fake Supabase Storage -----------------------------------------------
    def _storage(self, method: str, path: str, req, body):
        if path.startswith("/storage/v1/object/list/"):
            bucket = urllib.parse.unquote(path[len("/storage/v1/object/list/"):])
            prefix = str((body or {}).get("prefix") or "").strip("/")
            keys = self.storage_keys(bucket)
            base = (prefix + "/") if prefix else ""
            entries: dict[str, dict] = {}
            for key in keys:
                if base and not key.startswith(base):
                    continue
                rest = key[len(base):] if base else key
                if not rest:
                    continue
                if "/" in rest:
                    folder = rest.split("/", 1)[0]
                    entries.setdefault(folder, {"name": folder, "id": None, "metadata": None})
                else:
                    entries[rest] = {"name": rest, "id": f"id-{rest}", "metadata": {"size": len(self.storage.get(bucket, {}).get(key, b""))}}
            ordered = [entries[name] for name in sorted(entries)]
            offset = int((body or {}).get("offset") or 0)
            limit = int((body or {}).get("limit") or 1000)
            return FakeResp(json.dumps(ordered[offset:offset + limit]).encode())
        if path.startswith("/storage/v1/object/"):
            rest = path[len("/storage/v1/object/"):]
            if "/" not in rest:
                bucket = urllib.parse.unquote(rest)
                if method == "DELETE":
                    prefixes = (body or {}).get("prefixes") or []
                    bucket_map = self.storage.setdefault(bucket, {})
                    for key in list(bucket_map):
                        if key in prefixes:
                            del bucket_map[key]
                    return FakeResp(b"[]")
                raise self._error(req.full_url, 405, {"message": "method not allowed"})
            bucket, key = rest.split("/", 1)
            bucket = urllib.parse.unquote(bucket)
            key = urllib.parse.unquote(key)
            bucket_map = self.storage.setdefault(bucket, {})
            if method in ("POST", "PUT"):
                bucket_map[key] = req.data or b""
                return FakeResp(json.dumps({"Key": f"{bucket}/{key}"}).encode())
            if method == "GET":
                if key not in bucket_map:
                    raise self._error(req.full_url, 404, {"message": "Object not found"})
                return FakeResp(bucket_map[key])
            if method == "HEAD":
                if key not in bucket_map:
                    raise self._error(req.full_url, 404, {"message": "Object not found"})
                return FakeResp(b"")
            if method == "DELETE":
                bucket_map.pop(key, None)
                return FakeResp(b"{}")
        raise self._error(req.full_url, 404, {"message": "unknown storage route"})

    def _matches(self, row: dict, params: dict) -> bool:
        for key, val in params.items():
            if key in ("select", "limit", "order", "on_conflict", "columns"):
                continue
            if val == "is.null":
                if row.get(key) is not None:
                    return False
            elif val.startswith("eq."):
                if str(row.get(key)) != val[3:]:
                    return False
            else:
                return False
        return True

    def _rest(self, method: str, table: str, params: dict, body, prefer: str):
        rows = self.tables.setdefault(table, [])
        if method == "GET":
            out = [dict(r) for r in rows if self._matches(r, params)]
            if table == "memberships" and "organisations" in params.get("select", ""):
                orgs = {o["id"]: o for o in self.tables["organisations"]}
                for r in out:
                    r["organisations"] = orgs.get(r["org_id"])
            order = params.get("order")
            if order:
                col, _, direction = order.partition(".")
                out.sort(key=lambda r: str(r.get(col) or ""), reverse=(direction == "desc"))
            limit = int(params.get("limit") or 0)
            if limit:
                out = out[:limit]
            return FakeResp(json.dumps(out).encode())
        if method == "POST":
            if table == "organisations":
                org = {
                    "id": f"org-{uuid.uuid4().hex[:8]}",
                    "name": (body or {}).get("name"),
                    "slug": (body or {}).get("slug"),
                    "branding_json": {},
                    "created_by": (body or {}).get("created_by"),
                    "created_at": "2026-01-01T00:00:00Z",
                }
                rows.append(org)
                return FakeResp(json.dumps([org] if "return=representation" in prefer else []).encode())
            if table == "memberships":
                if self.fail_membership_insert:
                    raise self._error("https://example.supabase.co/rest/v1/memberships", 500, {"message": "boom"})
                existing = next((m for m in rows if m["org_id"] == (body or {}).get("org_id") and m["user_id"] == (body or {}).get("user_id")), None)
                if existing:
                    existing.update(body or {})
                else:
                    rows.append(dict(body or {}))
                return FakeResp(b"")
            if table == "workspaces":
                existing = next((w for w in rows if w["id"] == (body or {}).get("id")), None)
                if existing:
                    existing.update(body or {})
                else:
                    rows.append({**(body or {}), "deleted_at": None})
                return FakeResp(b"")
            if table == "invitations":
                existing = next((i for i in rows if i.get("token_hash") == (body or {}).get("token_hash")), None)
                if existing:
                    raise self._error("https://example.supabase.co/rest/v1/invitations", 409, {"message": "duplicate token"})
                invite = {
                    "id": f"inv-{uuid.uuid4().hex[:8]}",
                    "accepted_at": None,
                    "created_at": "2026-01-02T00:00:00Z",
                    **(body or {}),
                }
                rows.append(invite)
                return FakeResp(json.dumps([dict(invite)] if "return=representation" in prefer else []).encode())
            if table == "audit_events":
                rows.append({"id": len(rows) + 1, **(body or {})})
                return FakeResp(b"")
            if table == "jobs":
                existing = next((j for j in rows if j["id"] == (body or {}).get("id")), None)
                if existing:
                    raise self._error("https://example.supabase.co/rest/v1/jobs", 409, {"message": "duplicate key"})
                row = dict(body or {})
                rows.append(row)
                return FakeResp(json.dumps([dict(row)] if "return=representation" in prefer else []).encode())
            if table == "workspace_versions":
                conflict = params.get("on_conflict", "")
                keys = [k for k in conflict.split(",") if k]
                existing = None
                if keys:
                    existing = next((r for r in rows if all(r.get(k) == (body or {}).get(k) for k in keys)), None)
                if existing is not None:
                    existing.update(body or {})
                    row = existing
                else:
                    row = {"id": f"ver-{uuid.uuid4().hex[:8]}", **(body or {})}
                    rows.append(row)
                return FakeResp(json.dumps([dict(row)] if "return=representation" in prefer else []).encode())
            rows.append(dict(body or {}))
            return FakeResp(json.dumps([dict(body or {})] if "return=representation" in prefer else []).encode())
        if method == "PATCH":
            updated = []
            for r in rows:
                if self._matches(r, params):
                    r.update(body or {})
                    updated.append(dict(r))
            return FakeResp(json.dumps(updated if "return=representation" in prefer else []).encode())
        if method == "DELETE":
            target = params.get("id", "")
            if table == "organisations" and target.startswith("eq."):
                oid = target[3:]
                self.tables["organisations"] = [o for o in rows if o["id"] != oid]
                self.tables["memberships"] = [m for m in self.tables["memberships"] if m["org_id"] != oid]
                self.tables["invitations"] = [i for i in self.tables["invitations"] if i["org_id"] != oid]
            else:
                self.tables[table] = [r for r in rows if not self._matches(r, params)]
            return FakeResp(b"")
        raise self._error("https://example.supabase.co", 405, {"message": "method not allowed"})


# ---------------------------------------------------------------------------
# Fixtures + helpers
# ---------------------------------------------------------------------------
@pytest.fixture
def supa(monkeypatch: pytest.MonkeyPatch):
    fake = FakeSupabase()
    monkeypatch.setenv("RP_AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-test")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-test")
    monkeypatch.setenv("RP_INSECURE_COOKIES", "1")
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    auth.clear_token_cache()
    yield fake
    auth.clear_token_cache()


@pytest.fixture
def api(supa: FakeSupabase):
    return TestClient(main.app)


def make_fake_workspace(fake: FakeSupabase, org_id: str, *, name: str = "Fake WS", kind: str = "uploaded") -> str:
    """Create a ready-looking local workspace record plus its DB row (no pipeline)."""
    ws_id = f"ws_{uuid.uuid4().hex[:10]}"
    manifest = {k: {"available": False, "reason": "Analysis has not been run."} for k in ws.MODULE_LABELS}
    meta = ws.create_workspace_record(
        name=name, kind=kind, source={"dataset_label": name, "filename": "orders.csv"},
        config=dict(ws.DEFAULT_CONFIG), mapping={}, mapping_summary=[], manifest=manifest,
        windows=None, categories=None, counts={"rows_raw": 10, "rows_clean": 10, "customers": 0},
        quality=None, normalize_report=None, workspace_id=ws_id,
    )
    meta["state"] = "ready_with_warnings"
    ws.save_workspace(meta)
    fake.add_workspace_row(ws_id, org_id, name=name, kind=kind)
    return ws_id


def seed_role(fake: FakeSupabase, role: str) -> tuple[str, str, str]:
    """Create a user with ``role`` in their own org and return (user_id, org_id, ws_id)."""
    uid = f"user-{role}-{uuid.uuid4().hex[:4]}"
    org_id = f"org-{role}-{uuid.uuid4().hex[:4]}"
    fake.add_user(f"{role}@example.com", "secret123", uid)
    fake.add_org(org_id, f"{role} org")
    fake.add_membership(org_id, uid, role)
    ws_id = make_fake_workspace(fake, org_id, name=f"{role} WS")
    return uid, org_id, ws_id


# ---------------------------------------------------------------------------
# Config / local mode
# ---------------------------------------------------------------------------
def test_required_mode_fail_fast_and_alias(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RP_AUTH_MODE", "required")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-test")
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    assert auth.auth_enabled() is True
    with pytest.raises(RuntimeError, match="SUPABASE_SERVICE_ROLE_KEY"):
        auth.validate_auth_config()
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-test")
    assert auth.validate_auth_config() == {"mode": "required", "ok": True}

    monkeypatch.setenv("RP_AUTH_MODE", "bogus")
    with pytest.raises(RuntimeError, match="Unsupported RP_AUTH_MODE"):
        auth.validate_auth_config()


def test_local_mode_auth_endpoints_do_not_call_provider(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RP_AUTH_MODE", "local")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    auth.clear_token_cache()
    client = TestClient(main.app)
    r = client.post("/api/auth/login", json={"email": "anyone@example.com", "password": "secret123"})
    assert r.status_code == 200
    assert r.json()["mode"] == "local"
    assert r.json()["user"]["is_local"] is True
    assert client.get("/api/orgs").json()["items"][0]["id"] == "local"
    assert client.post("/api/auth/logout").json() == {"ok": True}
    assert client.get("/docs").status_code == 200


# ---------------------------------------------------------------------------
# Auth proxy endpoints
# ---------------------------------------------------------------------------
def test_login_sets_httponly_cookie_and_creates_personal_org(supa: FakeSupabase, api: TestClient):
    supa.add_user("owner@example.com", "secret123", "user-owner")
    r = api.post("/api/auth/login", json={"email": "owner@example.com", "password": "secret123"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "supabase"
    assert body["authenticated"] is True
    assert body["user"] == {"id": "user-owner", "email": "owner@example.com", "role": "authenticated", "is_local": False}
    set_cookie = r.headers.get("set-cookie", "")
    assert "sb-access-token=" in set_cookie
    assert "HttpOnly" in set_cookie
    # Personal org + owner membership were bootstrapped once.
    assert len(supa.tables["organisations"]) == 1
    assert supa.tables["memberships"][0]["role"] == "owner"
    assert supa.tables["memberships"][0]["user_id"] == "user-owner"

    # The cookie authenticates subsequent requests (browser flow).
    me = api.get("/api/auth/me").json()
    assert me["authenticated"] is True
    assert me["user"]["id"] == "user-owner"
    orgs = api.get("/api/orgs").json()["items"]
    assert len(orgs) == 1 and orgs[0]["role"] == "owner"

    # Logging in again reuses the existing org instead of creating a second one.
    api.post("/api/auth/login", json={"email": "owner@example.com", "password": "secret123"})
    assert len(supa.tables["organisations"]) == 1


def test_login_bad_password_maps_provider_400_to_401(supa: FakeSupabase, api: TestClient):
    supa.add_user("owner@example.com", "secret123", "user-owner")
    r = api.post("/api/auth/login", json={"email": "owner@example.com", "password": "wrong-password"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid login credentials"
    assert "sb-access-token" not in r.headers.get("set-cookie", "")
    assert api.get("/api/auth/me").json()["authenticated"] is False


def test_signup_session_and_email_confirmation_paths(supa: FakeSupabase, api: TestClient):
    r = api.post("/api/auth/signup", json={"email": "new@example.com", "password": "secret123", "display_name": "New User"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["authenticated"] is True
    assert body["email_confirmation_required"] is False
    assert body["user"]["email"] == "new@example.com"
    assert "sb-access-token" in r.headers.get("set-cookie", "")
    assert len(supa.tables["organisations"]) == 1  # personal org created for confirmed session

    r2 = api.post("/api/auth/signup", json={"email": "pending@example.com", "password": "secret123"})
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["authenticated"] is False
    assert b2["email_confirmation_required"] is True
    assert b2["user"] is None
    assert len(supa.tables["organisations"]) == 1  # no org until the email is confirmed


def test_logout_calls_provider_and_clears_cookie(supa: FakeSupabase, api: TestClient):
    supa.add_user("owner@example.com", "secret123", "user-owner")
    api.post("/api/auth/login", json={"email": "owner@example.com", "password": "secret123"})
    assert api.get("/api/auth/me").json()["authenticated"] is True
    r = api.post("/api/auth/logout")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert supa.auth_logouts and supa.auth_logouts[0].startswith("tok-user-owner")
    assert api.get("/api/auth/me").json()["authenticated"] is False


def test_anonymous_me_and_orgs_in_supabase_mode(supa: FakeSupabase, api: TestClient):
    me = api.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == {"mode": "supabase", "authenticated": False, "user": None}
    assert api.get("/api/orgs").status_code == 401


def test_required_mode_alias_enforces_rbac_like_supabase(supa: FakeSupabase, api: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RP_AUTH_MODE", "required")
    uid, _org, ws_id = seed_role(supa, "viewer")
    headers = supa.bearer(uid)
    # Public demo reads stay open; private workspaces require a token.
    assert api.get("/api/overview").status_code == 200
    assert api.get(f"/api/workspaces/{ws_id}").status_code == 401
    # A viewer can read their own workspace but cannot change it.
    assert api.get(f"/api/workspaces/{ws_id}", headers=headers).status_code == 200
    assert api.patch(f"/api/workspaces/{ws_id}", headers=headers, json={"name": "x"}).status_code == 403
    assert api.get("/docs").status_code == 404
    me = api.get("/api/auth/me", headers=headers).json()
    assert me["mode"] == "required" and me["authenticated"] is True and me["user"]["id"] == uid
    orgs = api.get("/api/orgs", headers=headers).json()["items"]
    assert orgs and orgs[0]["role"] == "viewer"


# ---------------------------------------------------------------------------
# Workspace list filtering
# ---------------------------------------------------------------------------
def test_workspace_list_filters_by_membership(supa: FakeSupabase, api: TestClient):
    supa.add_user("alice@example.com", "secret123", "user-alice")
    supa.add_user("bob@example.com", "secret123", "user-bob")
    supa.add_org("org-a", "A")
    supa.add_org("org-b", "B")
    supa.add_membership("org-a", "user-alice", "viewer")
    supa.add_membership("org-b", "user-bob", "owner")
    ws_a = make_fake_workspace(supa, "org-a", name="Alice Visible")
    ws_b = make_fake_workspace(supa, "org-b", name="Bob Only")
    ws_orphan = make_fake_workspace(supa, "org-b", name="No DB Row")
    supa.tables["workspaces"] = [w for w in supa.tables["workspaces"] if w["id"] != ws_orphan]

    anon_ids = [w["id"] for w in api.get("/api/workspaces").json()["items"]]
    assert anon_ids == ["demo"]

    alice = api.get("/api/workspaces", headers=supa.bearer("user-alice")).json()["items"]
    alice_ids = [w["id"] for w in alice]
    assert "demo" in alice_ids and ws_a in alice_ids
    assert ws_b not in alice_ids and ws_orphan not in alice_ids
    assert next(w for w in alice if w["id"] == ws_a)["role"] == "viewer"

    bob_ids = [w["id"] for w in api.get("/api/workspaces", headers=supa.bearer("user-bob")).json()["items"]]
    assert "demo" in bob_ids and ws_b in bob_ids
    assert ws_a not in bob_ids and ws_orphan not in bob_ids


# ---------------------------------------------------------------------------
# Role x endpoint matrix
# ---------------------------------------------------------------------------
READ_ENDPOINTS = [
    ("GET", "/api/workspaces/{ws}"),
    ("GET", "/api/workspaces/{ws}/jobs"),
    ("GET", "/api/overview?workspace={ws}"),
    ("GET", "/api/forecast?workspace={ws}"),
    ("GET", "/api/segments?workspace={ws}"),
    ("GET", "/api/churn-clv?workspace={ws}"),
    ("GET", "/api/elasticity?workspace={ws}"),
    ("GET", "/api/insights?workspace={ws}"),
    ("GET", "/api/customers/filters?workspace={ws}"),
    ("GET", "/api/customers?workspace={ws}"),
    ("POST", "/api/simulate/pricing?workspace={ws}"),
    ("POST", "/api/simulate/targeting?workspace={ws}"),
    ("GET", "/api/workspaces/{ws}/exports/forecast.csv"),
    ("GET", "/api/workspaces/{ws}/report.pdf"),
]


@pytest.mark.parametrize("role", ["viewer", "editor", "admin", "owner"])
def test_every_member_role_can_read(supa: FakeSupabase, api: TestClient, monkeypatch: pytest.MonkeyPatch, role: str):
    uid, _org, ws_id = seed_role(supa, role)
    headers = supa.bearer(uid)
    for method, template in READ_ENDPOINTS:
        kwargs = {"json": {}} if method == "POST" else {}
        r = api.request(method, template.format(ws=ws_id), headers=headers, **kwargs)
        # 404/401/403 would mean the role gate rejected a legitimate member; a 409 only
        # means this fake workspace has no trained artifacts yet.
        assert r.status_code not in (401, 403, 404), (role, method, template, r.status_code, r.text)
    # Assistant chat is workspace-scoped in the body and allowed for every member role.
    called: list[dict] = []
    monkeypatch.setattr(main, "assistant_chat", lambda messages, page, workspace="demo": called.append({"workspace": workspace}) or {"reply": "ok"})
    r = api.post("/api/assistant/chat", headers=headers, json={"messages": [{"role": "user", "content": "hi"}], "workspace": ws_id})
    assert r.status_code == 200, r.text
    assert called and called[0]["workspace"] == ws_id


@pytest.mark.parametrize(
    "role,expected_patch",
    [("viewer", 403), ("editor", 200), ("admin", 200), ("owner", 200)],
)
def test_patch_settings_requires_editor(supa: FakeSupabase, api: TestClient, role: str, expected_patch: int):
    uid, _org, ws_id = seed_role(supa, role)
    r = api.patch(f"/api/workspaces/{ws_id}", headers=supa.bearer(uid), json={"name": f"{role} renamed"})
    assert r.status_code == expected_patch, r.text
    if expected_patch == 200:
        assert r.json()["name"] == f"{role} renamed"
        assert supa.events("workspace.update"), "settings change should be audited"


@pytest.mark.parametrize(
    "role,expected_run",
    [("viewer", 403), ("editor", 400), ("admin", 400), ("owner", 400)],
)
def test_run_requires_editor(supa: FakeSupabase, api: TestClient, role: str, expected_run: int):
    uid, _org, ws_id = seed_role(supa, role)
    r = api.post(f"/api/workspaces/{ws_id}/run", headers=supa.bearer(uid), json={})
    # editor+ passes the role gate and fails validation (fake workspace has no stored lines).
    assert r.status_code == expected_run, r.text


@pytest.mark.parametrize("role,expected", [("viewer", 403), ("editor", 403), ("admin", 403), ("owner", 204)])
def test_delete_requires_owner(supa: FakeSupabase, api: TestClient, role: str, expected: int):
    uid, org_id, ws_id = seed_role(supa, role)
    r = api.delete(f"/api/workspaces/{ws_id}", headers=supa.bearer(uid))
    assert r.status_code == expected, r.text
    row = supa.workspace_row(ws_id)
    if expected == 204:
        assert not ws.workspace_dir(ws_id).exists()
        assert row is not None and row.get("deleted_at") is not None
        ev = supa.events("workspace.delete")
        assert len(ev) == 1 and ev[0]["org_id"] == org_id and ev[0]["target_id"] == ws_id
    else:
        assert row is not None and row.get("deleted_at") is None
        assert ws.workspace_dir(ws_id).exists()


@pytest.mark.parametrize("role,expected", [("viewer", 403), ("editor", 200), ("admin", 200), ("owner", 200)])
def test_upload_requires_editor_anywhere(supa: FakeSupabase, api: TestClient, monkeypatch: pytest.MonkeyPatch, role: str, expected: int):
    uid, _org, _ws = seed_role(supa, role)

    async def fake_save_upload(file, workspace_name, owner_id=None):
        return {"upload_id": "up_test", "filename": "orders.csv", "sheet": None, "columns": ["a"], "suggested_mapping": {}}

    monkeypatch.setattr(main.upload_mod, "save_upload", fake_save_upload)
    r = api.post("/api/workspaces/uploads", headers=supa.bearer(uid), files={"file": ("orders.csv", b"a\n1\n", "text/csv")})
    assert r.status_code == expected, r.text


def test_staged_upload_access_is_role_and_owner_scoped(supa: FakeSupabase, api: TestClient):
    editor_uid, _org, _ws = seed_role(supa, "editor")
    headers = supa.bearer(editor_uid)
    csv_bytes = b"Order ID,Order Date,Product,Quantity,Revenue\nA1,2023-01-03,Mug,1,4.5\n"
    r = api.post(
        "/api/workspaces/uploads", headers=headers,
        files={"file": ("orders.csv", csv_bytes, "text/csv")},
    )
    assert r.status_code == 200, r.text
    upload_id = r.json()["upload_id"]
    try:
        # The uploader can re-read and preview their own staged file.
        assert api.get(f"/api/workspaces/uploads/{upload_id}", headers=headers).status_code == 200
        own_preview = api.post(
            f"/api/workspaces/uploads/{upload_id}/preview", headers=headers, json={"mapping": {}},
        )
        assert own_preview.status_code not in (401, 403, 404), own_preview.text
        own_create = api.post(
            "/api/workspaces", headers=headers,
            json={"upload_id": upload_id, "name": "Mine", "mapping": {}},
        )
        assert own_create.status_code not in (401, 403, 404), own_create.text
        # A viewer cannot use any upload flow endpoint, even with a valid upload id.
        viewer_uid, _vorg, _vws = seed_role(supa, "viewer")
        viewer_headers = supa.bearer(viewer_uid)
        assert api.get(f"/api/workspaces/uploads/{upload_id}", headers=viewer_headers).status_code == 403
        assert api.post(
            f"/api/workspaces/uploads/{upload_id}/preview", headers=viewer_headers, json={"mapping": {}},
        ).status_code == 403
        assert api.post(
            "/api/workspaces", headers=viewer_headers,
            json={"upload_id": upload_id, "name": "Nope", "mapping": {}},
        ).status_code == 403
        # An editor in another org gets the same 404 as a missing upload (no existence leak),
        # for introspection, preview and workspace creation alike.
        supa.add_user("other-editor@example.com", "secret123", "user-other-editor")
        supa.add_org("org-other-editor", "Other Org")
        supa.add_membership("org-other-editor", "user-other-editor", "editor")
        other_headers = supa.bearer("user-other-editor")
        for method, path, extra in (
            ("GET", f"/api/workspaces/uploads/{upload_id}", {}),
            ("POST", f"/api/workspaces/uploads/{upload_id}/preview", {"json": {"mapping": {}}}),
            ("POST", "/api/workspaces", {"json": {"upload_id": upload_id, "name": "Stolen", "mapping": {}}}),
        ):
            resp = api.request(method, path, headers=other_headers, **extra)
            assert resp.status_code == 404, (method, path, resp.status_code, resp.text)
            assert resp.json()["detail"].startswith("Upload not found")
        # Failed cross-user attempts must not consume or alter the owner's staged upload.
        assert api.get(f"/api/workspaces/uploads/{upload_id}", headers=headers).status_code == 200
    finally:
        upload_mod.delete_staging(upload_id)


def test_demo_stays_public_and_readonly(supa: FakeSupabase, api: TestClient):
    # Anonymous visitors can read the built-in demo.
    assert api.get("/api/health").status_code == 200
    assert api.get("/api/overview").status_code == 200
    assert api.get("/api/workspaces/demo").status_code == 200
    assert api.get("/api/workspaces/demo/report.pdf").status_code == 200

    uid, _org, _ws = seed_role(supa, "owner")
    headers = supa.bearer(uid)
    assert api.patch("/api/workspaces/demo", headers=headers, json={"name": "Hacked"}).status_code == 403
    assert api.delete("/api/workspaces/demo", headers=headers).status_code == 403
    assert api.post("/api/workspaces/demo/run", headers=headers, json={}).status_code == 403
    # Scenario export is a read-only simulator/export: everybody (including demo) may run it.
    assert api.post("/api/workspaces/demo/exports/scenario", headers=headers, json={"type": "pricing", "inputs": {}}).status_code == 200
    assert api.post("/api/workspaces/demo/exports/scenario", json={"type": "pricing", "inputs": {}}).status_code == 200


# ---------------------------------------------------------------------------
# Anonymous / cross-tenant / invalid token
# ---------------------------------------------------------------------------
def test_anonymous_cannot_touch_private_workspaces(supa: FakeSupabase, api: TestClient, monkeypatch: pytest.MonkeyPatch):
    owner_uid, _org, ws_id = seed_role(supa, "owner")
    assert api.get(f"/api/workspaces/{ws_id}").status_code == 401
    assert api.get(f"/api/workspaces/{ws_id}/jobs").status_code == 401
    for path in (
        "/api/overview", "/api/forecast", "/api/segments", "/api/churn-clv", "/api/elasticity", "/api/insights",
        "/api/customers", "/api/customers/filters",
    ):
        assert api.get(f"{path}?workspace={ws_id}").status_code == 401, path
    assert api.post(f"/api/simulate/pricing?workspace={ws_id}", json={}).status_code == 401
    assert api.post(f"/api/simulate/targeting?workspace={ws_id}", json={}).status_code == 401
    assert api.get(f"/api/workspaces/{ws_id}/exports/forecast.csv").status_code == 401
    assert api.get(f"/api/workspaces/{ws_id}/report.pdf").status_code == 401
    assert api.patch(f"/api/workspaces/{ws_id}", json={"name": "x"}).status_code == 401
    assert api.delete(f"/api/workspaces/{ws_id}").status_code == 401
    assert api.post(f"/api/workspaces/{ws_id}/run", json={}).status_code == 401
    assert api.post("/api/workspaces/uploads", files={"file": ("a.csv", b"a\n1\n", "text/csv")}).status_code == 401
    assert api.get("/api/workspaces/uploads/up_x").status_code == 401
    assert api.get("/api/assistant/status?workspace=" + ws_id).status_code == 401

    called: list = []
    monkeypatch.setattr(main, "assistant_chat", lambda *a, **k: called.append(1) or {"reply": "nope"})
    r = api.post("/api/assistant/chat", json={"messages": [{"role": "user", "content": "hi"}], "workspace": ws_id})
    assert r.status_code == 401
    assert called == []
    # Unknown/invalid bearer token is rejected as 401 too.
    assert api.get(f"/api/workspaces/{ws_id}", headers={"Authorization": "Bearer not-a-token"}).status_code == 401


def test_cross_tenant_access_returns_404_without_leaking(supa: FakeSupabase, api: TestClient, monkeypatch: pytest.MonkeyPatch):
    _owner_uid, _org, ws_id = seed_role(supa, "owner")
    supa.add_user("mallory@example.com", "secret123", "user-mallory")
    supa.add_org("org-mallory", "Mallory")
    supa.add_membership("org-mallory", "user-mallory", "owner")
    headers = supa.bearer("user-mallory")

    paths: list[tuple[str, str, dict]] = [
        ("GET", f"/api/workspaces/{ws_id}", {}),
        ("GET", f"/api/workspaces/{ws_id}/jobs", {}),
        ("GET", f"/api/overview?workspace={ws_id}", {}),
        ("GET", f"/api/forecast?workspace={ws_id}", {}),
        ("GET", f"/api/segments?workspace={ws_id}", {}),
        ("GET", f"/api/churn-clv?workspace={ws_id}", {}),
        ("GET", f"/api/elasticity?workspace={ws_id}", {}),
        ("GET", f"/api/insights?workspace={ws_id}", {}),
        ("GET", f"/api/customers?workspace={ws_id}", {}),
        ("POST", f"/api/simulate/pricing?workspace={ws_id}", {"json": {}}),
        ("POST", f"/api/simulate/targeting?workspace={ws_id}", {"json": {}}),
        ("GET", f"/api/workspaces/{ws_id}/exports/forecast.csv", {}),
        ("GET", f"/api/workspaces/{ws_id}/report.pdf", {}),
        ("GET", "/api/assistant/status?workspace=" + ws_id, {}),
    ]
    for method, path, extra in paths:
        r = api.request(method, path, headers=headers, **extra)
        assert r.status_code == 404, (method, path, r.status_code, r.text)
        assert r.json()["detail"] == "Workspace not found."
    assert api.patch(f"/api/workspaces/{ws_id}", headers=headers, json={"name": "pwned"}).status_code == 404
    assert api.delete(f"/api/workspaces/{ws_id}", headers=headers).status_code == 404
    assert api.post(f"/api/workspaces/{ws_id}/run", headers=headers, json={}).status_code == 404
    assert api.get("/api/workspaces", headers=headers).json()["items"][0]["id"] == "demo"

    called: list = []
    monkeypatch.setattr(main, "assistant_chat", lambda *a, **k: called.append(1) or {"reply": "nope"})
    r = api.post("/api/assistant/chat", headers=headers, json={"messages": [{"role": "user", "content": "hi"}], "workspace": ws_id})
    assert r.status_code == 404
    assert called == []
    # The workspace itself is untouched.
    assert ws.load_workspace(ws_id)["name"] != "pwned"


def test_db_unavailable_returns_503(supa: FakeSupabase, api: TestClient):
    uid, _org, ws_id = seed_role(supa, "owner")
    headers = supa.bearer(uid)
    supa.fail_all_db = True
    r = api.get(f"/api/workspaces/{ws_id}", headers=headers)
    assert r.status_code == 503
    assert r.json()["detail"] == "Workspace authorization store is unavailable."
    assert api.get("/api/workspaces", headers=headers).json()["items"] == [{"id": "demo", **{k: v for k, v in api.get("/api/workspaces").json()["items"][0].items() if k != "id"}}]
    assert api.get("/api/orgs", headers=headers).status_code == 503


# ---------------------------------------------------------------------------
# Docs, assistant status hardening
# ---------------------------------------------------------------------------
def test_hosted_mode_hides_docs_and_provider_details(supa: FakeSupabase, api: TestClient):
    assert api.get("/docs").status_code == 404
    assert api.get("/openapi.json").status_code == 404

    status = api.get("/api/assistant/status")
    assert status.status_code == 200
    body = status.json()
    assert set(body.keys()) <= {"configured", "reason"}
    assert not {"config_file", "provider", "model", "config_path"} & set(body.keys())

    uid, _org, ws_id = seed_role(supa, "viewer")
    scoped = api.get(f"/api/assistant/status?workspace={ws_id}", headers=supa.bearer(uid))
    assert scoped.status_code == 200
    scoped_body = scoped.json()
    assert scoped_body["workspace"]["id"] == ws_id
    assert "config_file" not in scoped_body and "provider" not in scoped_body and "model" not in scoped_body


# ---------------------------------------------------------------------------
# Workspace registration + audit
# ---------------------------------------------------------------------------
def test_create_workspace_registers_db_row_and_audit(supa: FakeSupabase, api: TestClient, monkeypatch: pytest.MonkeyPatch):
    uid, _org, _ = seed_role(supa, "editor")
    supa.tables["organisations"].clear()  # force personal-org bootstrap on create
    supa.tables["memberships"].clear()
    supa.tables["workspaces"].clear()
    ws_id = f"ws_{uuid.uuid4().hex[:10]}"
    manifest = {k: {"available": False, "reason": "queued"} for k in ws.MODULE_LABELS}
    meta = ws.create_workspace_record(
        name="DB Registered", kind="uploaded", source={"dataset_label": "DB Registered"},
        config=dict(ws.DEFAULT_CONFIG), mapping={}, mapping_summary=[], manifest=manifest,
        windows=None, categories=None, counts={"rows_raw": 5, "rows_clean": 5, "customers": 0},
        quality=None, normalize_report=None, workspace_id=ws_id,
    )
    job = {"id": "job_test123456", "version": "v1", "state": "queued"}
    monkeypatch.setattr(
        main.upload_mod, "create_workspace_from_upload",
        lambda **kwargs: (meta, job),
    )
    r = api.post("/api/workspaces", headers=supa.bearer(uid), json={"upload_id": "up_x", "name": "DB Registered", "mapping": {}})
    assert r.status_code == 201, r.text
    assert r.json()["workspace"]["id"] == ws_id

    orgs = supa.tables["organisations"]
    assert len(orgs) == 1
    row = supa.workspace_row(ws_id)
    assert row is not None
    assert row["org_id"] == orgs[0]["id"]
    assert row["name"] == "DB Registered"
    assert row["created_by"] == uid
    ev = supa.events("workspace.create")
    assert len(ev) == 1 and ev[0]["org_id"] == orgs[0]["id"] and ev[0]["target_id"] == ws_id

    # The creator now sees the workspace (with their role) in the filtered list.
    listed = api.get("/api/workspaces", headers=supa.bearer(uid)).json()["items"]
    mine = next((w for w in listed if w["id"] == ws_id), None)
    assert mine is not None and mine["role"] == "owner"


# ---------------------------------------------------------------------------
# DB helper unit tests
# ---------------------------------------------------------------------------
def test_ensure_personal_org_rolls_back_orphan_org_on_membership_failure(supa: FakeSupabase):
    supa.add_user("new@example.com", "secret123", "user-new")
    supa.fail_membership_insert = True
    with pytest.raises(db.DatabaseError):
        db.ensure_personal_org("user-new", "new@example.com")
    assert supa.tables["organisations"] == []
    assert supa.tables["memberships"] == []
    # Once the transient failure clears, bootstrap works.
    supa.fail_membership_insert = False
    org = db.ensure_personal_org("user-new", "new@example.com")
    assert org["role"] == "owner" and org["slug"].startswith("new-")
    assert len(supa.tables["organisations"]) == 1


def test_db_helpers_register_soft_delete_and_audit(supa: FakeSupabase):
    supa.add_org("org-1", "Org One")
    ws_id = f"ws_{uuid.uuid4().hex[:10]}"
    db.register_workspace(org_id="org-1", workspace_id=ws_id, name="Registered", kind="sample", created_by="user-x", state="queued")
    assert db.get_workspace_org_role(ws_id, "user-x") == ("org-1", None)
    supa.add_membership("org-1", "user-x", "editor")
    assert db.get_workspace_org_role(ws_id, "user-x") == ("org-1", "editor")
    assert db.get_workspace_org_role("ws_doesnotexist", "user-x") == (None, None)

    # Upsert keeps the same row.
    db.register_workspace(org_id="org-1", workspace_id=ws_id, name="Renamed", kind="sample", created_by="user-x", state="queued")
    assert len(supa.tables["workspaces"]) == 1 and supa.tables["workspaces"][0]["name"] == "Renamed"

    db.soft_delete_workspace(ws_id)
    assert db.get_workspace_org_role(ws_id, "user-x") == (None, None)

    # Audit logging is best-effort: a failing store must never raise.
    db.log_audit_event("org-1", "user-x", "workspace.test", "workspace", ws_id, {"k": "v"})
    assert supa.tables["audit_events"][-1]["action"] == "workspace.test"
    supa.fail_all_db = True
    db.log_audit_event("org-1", "user-x", "workspace.ignored", "workspace", ws_id)


def test_supabase_auth_request_error_mapping(supa: FakeSupabase, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-test")
    # 500 on a non-auth path must stay 500 (regression: "token" in path forced 401).
    with pytest.raises(Exception) as exc:
        auth.supabase_auth_request("POST", "some-token-route")
    assert getattr(exc.value, "status_code", None) == 404
    # Missing config -> 503.
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    with pytest.raises(Exception) as exc2:
        auth.supabase_auth_request("POST", "token?grant_type=password", body={})
    assert getattr(exc2.value, "status_code", None) == 503


def test_token_cache_cleared_on_logout(supa: FakeSupabase, api: TestClient):
    supa.add_user("owner@example.com", "secret123", "user-owner")
    r = api.post("/api/auth/login", json={"email": "owner@example.com", "password": "secret123"})
    token = r.cookies.get("sb-access-token")
    assert token
    assert api.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["authenticated"] is True
    api.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    # Token cache was flushed, so the revoked token must be re-verified against the provider.
    del supa.tokens[token]
    assert api.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["authenticated"] is False
