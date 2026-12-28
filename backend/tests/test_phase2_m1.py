"""Unit tests for Phase 2 M1 foundations (Supabase Auth, Storage, Vercel config, SQL)."""
from __future__ import annotations

import json
import urllib.error
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app import auth, main, storage

ROOT = Path(__file__).resolve().parents[2]


def test_local_storage_roundtrip_and_traversal(tmp_path: Path):
    backend = storage.LocalStorageBackend(root=tmp_path)
    key = backend.put_bytes("retailpulse-artifacts", "ws_1234567890/v1/forecast.json", b'{"ok": true}', "application/json")
    assert key == "retailpulse-artifacts/ws_1234567890/v1/forecast.json"
    assert backend.exists("retailpulse-artifacts", "ws_1234567890/v1/forecast.json")
    assert json.loads(backend.get_bytes("retailpulse-artifacts", "ws_1234567890/v1/forecast.json")) == {"ok": True}
    backend.delete("retailpulse-artifacts", "ws_1234567890/v1/forecast.json")
    assert not backend.exists("retailpulse-artifacts", "ws_1234567890/v1/forecast.json")
    with pytest.raises(storage.StorageError):
        backend.put_bytes("retailpulse-artifacts", "../escape.txt", b"no")


def test_supabase_storage_requires_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.setenv("RP_STORAGE_MODE", "supabase")
    with pytest.raises(storage.StorageError):
        storage.get_storage()


def test_supabase_storage_mocked_http_and_50mb_cap(monkeypatch: pytest.MonkeyPatch):
    captured: list[tuple[str, str]] = []

    class FakeResp:
        def __init__(self, body: bytes = b"{}"):
            self._body = body

        def read(self) -> bytes:
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=0):
        captured.append((req.get_method(), req.full_url))
        if req.get_method() == "GET":
            return FakeResp(b"hello")
        return FakeResp(b"")

    monkeypatch.setattr(storage.urllib.request, "urlopen", fake_urlopen)
    sb = storage.SupabaseStorageBackend(url="https://example.supabase.co", service_role_key="srv-test")
    sb.put_bytes("retailpulse-uploads", "ws_1234567890/orders.csv", b"a,b\n1,2\n", "text/csv")
    assert sb.get_bytes("retailpulse-uploads", "ws_1234567890/orders.csv") == b"hello"
    assert sb.exists("retailpulse-uploads", "ws_1234567890/orders.csv") is True
    sb.delete("retailpulse-uploads", "ws_1234567890/orders.csv")
    assert [m for m, _ in captured] == ["POST", "GET", "HEAD", "DELETE"]

    with pytest.raises(storage.StorageError, match="50 MB"):
        sb.put_bytes("retailpulse-uploads", "big.csv", b"x" * (storage.MAX_SUPABASE_FILE_BYTES + 1))


def test_auth_local_mode_and_me_endpoint(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RP_AUTH_MODE", "local")
    assert auth.validate_auth_config()["mode"] == "local"
    client = TestClient(main.app)
    r = client.get("/api/auth/me")
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "local"
    assert body["authenticated"] is True
    assert body["user"]["is_local"] is True


def test_auth_supabase_mode_fail_fast_and_verify(monkeypatch: pytest.MonkeyPatch):
    auth.clear_token_cache()
    monkeypatch.setenv("RP_AUTH_MODE", "supabase")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SUPABASE_URL"):
        auth.validate_auth_config()

    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-test")
    assert auth.validate_auth_config()["mode"] == "supabase"

    client = TestClient(main.app)
    r = client.get("/api/auth/me")
    assert r.status_code == 200
    assert r.json()["authenticated"] is False

    class FakeResp:
        def read(self):
            return json.dumps({"id": "user-123", "email": "owner@example.com", "role": "authenticated"}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(auth.urllib.request, "urlopen", lambda req, timeout=0: FakeResp())
    r2 = client.get("/api/auth/me", headers={"Authorization": "Bearer good-tok"})
    assert r2.status_code == 200
    assert r2.json()["user"] == {
        "id": "user-123",
        "email": "owner@example.com",
        "role": "authenticated",
        "is_local": False,
    }

    def raise_401(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, BytesIO(b"{}"))

    monkeypatch.setattr(auth.urllib.request, "urlopen", raise_401)
    with pytest.raises(HTTPException) as exc:
        auth.verify_supabase_token("bad-tok")
    assert exc.value.status_code == 401


def test_vercel_and_supabase_files_present():
    vercel_cfg = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert vercel_cfg["outputDirectory"] == "frontend/dist"
    assert any(r["destination"] == "/api/index.py" for r in vercel_cfg["rewrites"])
    assert (ROOT / "api" / "index.py").is_file()

    slim_lines = [
        line.strip().lower()
        for line in (ROOT / "backend" / "requirements-vercel.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    for heavy in ("xgboost", "lightgbm", "scikit-learn"):
        assert not any(line.startswith(heavy) for line in slim_lines)

    sql = (ROOT / "supabase" / "migrations" / "0001_phase2_schema.sql").read_text(encoding="utf-8")
    for table in ("organisations", "memberships", "workspaces", "workspace_versions", "jobs", "share_links"):
        assert f"public.{table}" in sql
    assert "enable row level security" in sql.lower()
    assert (ROOT / ".github" / "workflows" / "train-workspace.yml").is_file()
