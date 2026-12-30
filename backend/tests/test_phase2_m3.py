"""Phase 2 M3 tests: hosted Supabase Storage mirror, durable GitHub Actions jobs,
remote worker, recovery, auth recovery flows, health probes and security headers.

Everything runs against an in-memory fake Supabase (Auth + PostgREST + Storage) via
``FakeSupabase`` from the M2 tests; no network or real credentials are used.
"""
from __future__ import annotations

import json
import urllib.request
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.auth as auth
import app.db as db
import app.hosted as hosted
import app.jobs as job_mod
import app.main as main
import app.storage as storage_mod
import app.workspaces as ws
from test_phase2_m2 import FakeSupabase


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch):
    f = FakeSupabase()
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-test")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-test")
    monkeypatch.setenv("RP_INSECURE_COOKIES", "1")
    monkeypatch.setattr(urllib.request, "urlopen", f.urlopen)
    auth.clear_token_cache()
    yield f
    auth.clear_token_cache()


@pytest.fixture
def hosted_env(fake: FakeSupabase, monkeypatch: pytest.MonkeyPatch):
    """Local auth + durable jobs + Supabase Storage (the hosted runtime shape)."""
    monkeypatch.setenv("RP_AUTH_MODE", "local")
    monkeypatch.setenv("RP_JOB_MODE", "github")
    monkeypatch.setenv("RP_STORAGE_MODE", "supabase")
    monkeypatch.setenv("RP_GITHUB_TOKEN", "ghs_test")
    monkeypatch.setenv("RP_GITHUB_REPOSITORY", "lavanyasangeeth22/final_project")
    for name in ("RP_GITHUB_REF", "RP_GITHUB_WORKFLOW", "RP_JOB_STALE_MINUTES",
                 "RP_WORKER_CALLBACK_URL", "RP_WORKER_SECRET"):
        monkeypatch.delenv(name, raising=False)
    return fake


@pytest.fixture
def auth_env(fake: FakeSupabase, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RP_AUTH_MODE", "supabase")
    monkeypatch.setenv("RP_STORAGE_MODE", "local")
    monkeypatch.setenv("RP_JOB_MODE", "local")
    return fake


def _workspace_with_source(fake: FakeSupabase, *, name: str = "Durable WS") -> str:
    ws_id = f"ws_{uuid.uuid4().hex[:10]}"
    manifest = {k: {"available": False, "reason": "Analysis has not been run."} for k in ws.MODULE_LABELS}
    meta = ws.create_workspace_record(
        name=name, kind="uploaded",
        source={"dataset_label": name, "filename": "orders.csv"},
        config=dict(ws.DEFAULT_CONFIG), mapping={}, mapping_summary=[], manifest=manifest,
        windows=None, categories=None, counts={"rows_raw": 4, "rows_clean": 4, "customers": 0},
        quality=None, normalize_report=None, workspace_id=ws_id,
    )
    meta["state"] = "failed"
    ws.save_workspace(meta)
    src = ws.workspace_dir(ws_id) / "source" / "normalized.parquet"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"PAR1fake-parquet")
    fake.add_workspace_row(ws_id, f"org-{uuid.uuid4().hex[:6]}", name=name)
    return ws_id


def _job_row(ws_id: str, job_id: str, *, state: str = "queued", version_tag: str = "v1",
             updated_at: str = "2026-01-01T00:00:00Z") -> dict:
    return {
        "id": job_id, "workspace_id": ws_id, "kind": "pipeline", "version_tag": version_tag,
        "state": state, "stage": state if state != "queued" else "queued", "progress_pct": 0,
        "message": "", "error_message": None, "error_stage": None, "result_json": {},
        "attempts": 0, "max_attempts": 2, "created_by": None,
        "queued_at": updated_at, "started_at": None, "finished_at": None, "updated_at": updated_at,
    }


# ---------------------------------------------------------------------------
# Hosted Storage mirror
# ---------------------------------------------------------------------------
def test_hosted_workspace_publish_hydrate_and_remote_listing(hosted_env: FakeSupabase, monkeypatch):
    ws_id = f"ws_{uuid.uuid4().hex[:10]}"
    manifest = {k: {"available": True, "warnings": []} for k in ws.MODULE_LABELS}
    meta = ws.create_workspace_record(
        name="Remote WS", kind="uploaded", source={"dataset_label": "Remote", "filename": "x.csv"},
        config=dict(ws.DEFAULT_CONFIG), mapping={}, mapping_summary=[], manifest=manifest,
        windows=None, categories=None, counts={"rows_raw": 1}, quality=None, normalize_report=None,
        workspace_id=ws_id,
    )
    meta["state"] = "ready"
    meta["active_version"] = "v1"
    ws.save_workspace(meta)
    vdir = ws.workspace_dir(ws_id) / "versions" / "v1" / "artifacts"
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / "forecast.json").write_text("{\"ok\": true}", encoding="utf-8")
    (ws.workspace_dir(ws_id) / "source").mkdir(parents=True, exist_ok=True)
    (ws.workspace_dir(ws_id) / "source" / "normalized.parquet").write_bytes(b"PAR1")

    assert hosted.publish_workspace_full(ws_id) is True
    keys = hosted_env.storage_keys("retailpulse-artifacts")
    assert f"workspaces/{ws_id}/workspace.json" in keys
    assert f"workspaces/{ws_id}/versions/v1/artifacts/forecast.json" in keys
    assert f"workspaces/{ws_id}/source/normalized.parquet" in keys
    # workspace.json must be published last.
    puts = [c for c in hosted_env.calls if c[0] == "POST" and c[1].startswith("/storage/v1/object/retailpulse-artifacts/")]
    assert puts[-1][1].endswith(f"/workspaces/{ws_id}/workspace.json")

    # Remote-only workspace is discovered by list_workspaces and hydrated on load.
    ws.delete_workspace_files(ws_id)
    assert not ws.workspace_meta_path(ws_id).exists()
    listed = [w["id"] for w in ws.list_workspaces()]
    assert ws_id in listed
    loaded = ws.load_workspace(ws_id)
    assert loaded["active_version"] == "v1" and loaded["state"] == "ready"
    assert (ws.workspace_dir(ws_id) / "versions" / "v1" / "artifacts" / "forecast.json").is_file()

    # New remote version published by another worker replaces the stale local cache.
    remote_dir = ws.workspace_dir(ws_id)
    meta2 = json.loads((remote_dir / "workspace.json").read_text(encoding="utf-8"))
    meta2["active_version"] = "v2"
    meta2["updated_at"] = "2026-12-31T00:00:00Z"
    meta2["last_error"] = "remote update"
    v2 = remote_dir / "versions" / "v2" / "artifacts"
    v2.mkdir(parents=True, exist_ok=True)
    (v2 / "forecast.json").write_text("{}", encoding="utf-8")
    # Simulate remote bytes directly so local cache is now older than Storage.
    hosted_env.storage_put(
        "retailpulse-artifacts", f"workspaces/{ws_id}/workspace.json", json.dumps(meta2).encode()
    )
    hosted_env.storage_put(
        "retailpulse-artifacts", f"workspaces/{ws_id}/versions/v2/artifacts/forecast.json", b"{}"
    )
    loaded2 = ws.load_workspace(ws_id)
    assert loaded2["active_version"] == "v2"
    assert (ws.workspace_dir(ws_id) / "versions" / "v2" / "artifacts" / "forecast.json").is_file()

    # Deleting removes every object under the workspace prefix.
    removed = hosted.delete_workspace_objects(ws_id)
    assert removed > 0
    assert not [k for k in hosted_env.storage_keys("retailpulse-artifacts") if k.startswith(f"workspaces/{ws_id}/")]
    ws.delete_workspace_files(ws_id)


def test_hosted_staging_roundtrip_and_delete(hosted_env: FakeSupabase):
    upload_id = f"up_{uuid.uuid4().hex[:12]}"
    sdir = ws.STAGING_ROOT / upload_id
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "original.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (sdir / "meta.json").write_text(json.dumps({"upload_id": upload_id}), encoding="utf-8")
    assert hosted.publish_staging(upload_id) is True
    keys = hosted_env.storage_keys("retailpulse-uploads")
    assert f"staging/{upload_id}/original.csv" in keys and f"staging/{upload_id}/meta.json" in keys
    # meta.json published last
    puts = [c for c in hosted_env.calls if c[0] == "POST" and c[1].startswith("/storage/v1/object/retailpulse-uploads/")]
    assert puts[-1][1].endswith(f"/staging/{upload_id}/meta.json")

    import shutil
    shutil.rmtree(sdir)
    assert hosted.ensure_staging_local(upload_id) is True
    assert (sdir / "original.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
    assert hosted.ensure_staging_local(upload_id) is False

    assert hosted.delete_staging_objects(upload_id) == 2
    assert not [k for k in hosted_env.storage_keys("retailpulse-uploads") if k.startswith(f"staging/{upload_id}/")]
    shutil.rmtree(sdir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Durable jobs: create, dispatch, cancel, retry, dispatch failure, recovery
# ---------------------------------------------------------------------------
def test_durable_job_run_dispatch_cancel_and_retry(hosted_env: FakeSupabase, monkeypatch):
    ws_id = _workspace_with_source(hosted_env)
    dispatched: list[tuple[str, str]] = []

    def fake_dispatch(job, meta=None):
        dispatched.append((job["id"], job["version"]))

    monkeypatch.setattr(job_mod, "dispatch_github_workflow", fake_dispatch)
    client = TestClient(main.app)

    r = client.post(f"/api/workspaces/{ws_id}/run", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    job_id = body["job_id"]
    assert body["job"]["state"] == "queued"
    assert dispatched == [(job_id, "v1")]
    row = next(j for j in hosted_env.tables["jobs"] if j["id"] == job_id)
    assert row["state"] == "queued" and row["version_tag"] == "v1"
    keys = hosted_env.storage_keys("retailpulse-artifacts")
    assert f"workspaces/{ws_id}/workspace.json" in keys
    assert f"workspaces/{ws_id}/source/normalized.parquet" in keys
    assert f"workspaces/{ws_id}/jobs/{job_id}.json" in keys

    # One active job per workspace.
    r2 = client.post(f"/api/workspaces/{ws_id}/run", json={})
    assert r2.status_code == 409

    listing = client.get(f"/api/workspaces/{ws_id}/jobs").json()["items"]
    assert listing[0]["id"] == job_id

    c = client.post(f"/api/workspaces/{ws_id}/jobs/{job_id}/cancel")
    assert c.status_code == 200, c.text
    assert c.json()["job"]["state"] == "cancelled"
    assert c.json()["workspace"]["state"] == "failed"
    assert c.json()["workspace"]["active_job_id"] is None
    row = next(j for j in hosted_env.tables["jobs"] if j["id"] == job_id)
    assert row["state"] == "cancelled"
    meta_remote = json.loads(
        hosted_env.storage["retailpulse-artifacts"][f"workspaces/{ws_id}/workspace.json"].decode()
    )
    assert meta_remote["state"] == "failed" and meta_remote["active_job_id"] is None

    # Cancelling an already cancelled job is idempotent; retry creates a fresh job.
    assert client.post(f"/api/workspaces/{ws_id}/jobs/{job_id}/cancel").json()["job"]["state"] == "cancelled"
    retry = client.post(f"/api/workspaces/{ws_id}/jobs/{job_id}/retry")
    assert retry.status_code == 200, retry.text
    job2 = retry.json()["job_id"]
    assert job2 != job_id and retry.json()["job"]["state"] == "queued"
    assert dispatched[-1] == (job2, "v1")

    # Retrying a queued job is rejected.
    assert client.post(f"/api/workspaces/{ws_id}/jobs/{job2}/retry").status_code == 409
    # Unknown job id is 404.
    assert client.post(f"/api/workspaces/{ws_id}/jobs/job_doesnotexist/cancel").status_code == 404
    client.post(f"/api/workspaces/{ws_id}/jobs/{job2}/cancel")


def test_durable_dispatch_failure_marks_job_failed(hosted_env: FakeSupabase, monkeypatch):
    ws_id = _workspace_with_source(hosted_env)

    def boom(job, meta=None):
        raise RuntimeError("GitHub workflow dispatch failed (HTTP 403).")

    monkeypatch.setattr(job_mod, "dispatch_github_workflow", boom)
    client = TestClient(main.app)
    r = client.post(f"/api/workspaces/{ws_id}/run", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["job"]["state"] == "failed"
    assert "remote analysis worker" in (body["job"]["error"] or "").lower()
    assert body["workspace"]["state"] == "failed"
    row = next(j for j in hosted_env.tables["jobs"] if j["id"] == body["job_id"])
    assert row["state"] == "failed" and row["error_message"]
    assert row["error_stage"] is None


def test_stale_durable_job_recovery_repairs_row_and_workspace(hosted_env: FakeSupabase, monkeypatch):
    ws_id = _workspace_with_source(hosted_env)
    old = "2020-01-01T00:00:00Z"
    stale_id = "job_stale000001"
    fresh_id = "job_fresh00001"
    hosted_env.tables["jobs"].append(_job_row(ws_id, stale_id, updated_at=old))
    hosted_env.tables["jobs"].append(_job_row(ws_id, fresh_id, updated_at="2099-01-01T00:00:00Z"))
    # Workspace is stuck queued with active_job_id pointing at the stale job.
    meta = ws.load_workspace(ws_id)
    meta["state"] = "queued"
    meta["active_job_id"] = stale_id
    ws.save_workspace(meta)
    hosted.publish_workspace(ws_id, ("meta",))

    recovered = job_mod.recover_stale_durable_jobs()
    assert recovered == [stale_id]
    stale = next(j for j in hosted_env.tables["jobs"] if j["id"] == stale_id)
    fresh = next(j for j in hosted_env.tables["jobs"] if j["id"] == fresh_id)
    assert stale["state"] == "failed" and "stopped responding" in stale["message"]
    assert fresh["state"] == "queued"
    repaired = ws.load_workspace(ws_id)
    assert repaired["state"] == "failed" and repaired["active_job_id"] is None


def test_worker_callback_requires_shared_secret(hosted_env: FakeSupabase, monkeypatch):
    ws_id = _workspace_with_source(hosted_env)
    job_id = "job_callback0001"
    hosted_env.tables["jobs"].append(_job_row(ws_id, job_id))
    client = TestClient(main.app)
    payload = {"job_id": job_id, "workspace_id": ws_id, "state": "running", "stage": "forecast", "progress": 55}

    monkeypatch.delenv("RP_WORKER_SECRET", raising=False)
    assert client.post("/api/internal/jobs/callback", json=payload).status_code == 503

    monkeypatch.setenv("RP_WORKER_SECRET", "s3cret-token")
    assert client.post("/api/internal/jobs/callback", json=payload).status_code == 403
    assert client.post(
        "/api/internal/jobs/callback", json=payload, headers={"X-RP-Worker-Token": "wrong"}
    ).status_code == 403

    ok = client.post("/api/internal/jobs/callback", json=payload, headers={"X-RP-Worker-Token": "s3cret-token"})
    assert ok.status_code == 200, ok.text
    row = next(j for j in hosted_env.tables["jobs"] if j["id"] == job_id)
    assert row["state"] == "running" and row["stage"] == "forecast" and row["progress_pct"] == 55


# ---------------------------------------------------------------------------
# Remote worker (run_remote_job) with mocked pipeline
# ---------------------------------------------------------------------------
def _seed_remote_workspace(fake: FakeSupabase, ws_id: str, *, active_version: str | None) -> dict:
    manifest = {k: {"available": True, "warnings": []} for k in ws.MODULE_LABELS}
    meta = {
        "id": ws_id, "name": "Remote Worker WS", "kind": "uploaded", "state": "queued",
        "active_version": active_version, "active_job_id": None, "updated_at": "2026-01-01T00:00:00Z",
        "config": dict(ws.DEFAULT_CONFIG), "manifest": manifest, "counts": {}, "windows": {},
        "quality": {}, "categories": [], "source": {"dataset_label": "Remote Worker WS"},
    }
    if active_version:
        meta["active_version"] = active_version
    fake.storage_put("retailpulse-artifacts", f"workspaces/{ws_id}/workspace.json", json.dumps(meta).encode())
    fake.storage_put("retailpulse-artifacts", f"workspaces/{ws_id}/source/normalized.parquet", b"PAR1")
    if active_version:
        fake.storage_put(
            "retailpulse-artifacts", f"workspaces/{ws_id}/versions/{active_version}/artifacts/forecast.json", b"{}"
        )
    return meta


def test_remote_worker_success_publishes_version_and_updates_db(hosted_env: FakeSupabase):
    from worker import run_remote_job as worker_mod

    ws_id = f"ws_{uuid.uuid4().hex[:10]}"
    job_id = "job_remote000001"
    _seed_remote_workspace(hosted_env, ws_id, active_version=None)
    hosted_env.add_workspace_row(ws_id, "org-remote", name="Remote Worker WS")
    hosted_env.tables["jobs"].append(_job_row(ws_id, job_id))
    # Stale object must be pruned on successful publish.
    hosted_env.storage_put("retailpulse-artifacts", f"workspaces/{ws_id}/versions/v0/stale.txt", b"old")

    def fake_pipeline(workspace_id: str, jid: str, root: Path):
        import shutil
        wdir = root / workspace_id
        # Mimic the real pipeline pruning old versions: the pruned keys must disappear from Storage.
        shutil.rmtree(wdir / "versions" / "v0", ignore_errors=True)
        meta = json.loads((wdir / "workspace.json").read_text(encoding="utf-8"))
        vdir = wdir / "versions" / "v1" / "artifacts"
        vdir.mkdir(parents=True, exist_ok=True)
        (vdir / "forecast.json").write_text("{\"rows\": 4}", encoding="utf-8")
        meta.update({
            "active_version": "v1", "active_job_id": None, "state": "ready",
            "updated_at": "2026-12-30T10:00:00Z", "counts": {"rows_raw": 4},
        })
        (wdir / "workspace.json").write_text(json.dumps(meta), encoding="utf-8")
        job = {
            "id": jid, "workspace_id": workspace_id, "state": "succeeded", "stage": "done",
            "progress": 100, "message": "Analysis complete — workspace is ready",
            "error": None, "version": "v1", "finished_at": "2026-12-30T10:00:00Z",
            "result": {"rows": 4},
        }
        (wdir / "jobs" / f"{jid}.json").write_text(json.dumps(job), encoding="utf-8")
        return {"returncode": 0, "cancelled": False, "timed_out": False, "job": job}

    code = worker_mod.run_remote_job(ws_id, job_id, "v1", pipeline_runner=fake_pipeline)
    assert code == 0
    keys = hosted_env.storage_keys("retailpulse-artifacts")
    assert f"workspaces/{ws_id}/versions/v1/artifacts/forecast.json" in keys
    assert f"workspaces/{ws_id}/versions/v0/stale.txt" not in keys
    remote_meta = json.loads(hosted_env.storage["retailpulse-artifacts"][f"workspaces/{ws_id}/workspace.json"])
    assert remote_meta["active_version"] == "v1" and remote_meta["state"] == "ready"
    row = next(j for j in hosted_env.tables["jobs"] if j["id"] == job_id)
    assert row["state"] == "succeeded" and row["progress_pct"] == 100 and row["stage"] == "done"
    assert row["attempts"] == 1 and row["started_at"] and row["finished_at"]
    assert row["result_json"] == {"rows": 4}
    versions = hosted_env.tables["workspace_versions"]
    assert len(versions) == 1 and versions[0]["version_tag"] == "v1"
    assert versions[0]["storage_prefix"] == f"workspaces/{ws_id}/versions/v1"
    ws_row = hosted_env.workspace_row(ws_id)
    assert ws_row["state"] == "ready"
    assert ws_row["active_version_id"] == versions[0]["id"]


def test_remote_worker_failure_keeps_previous_version_and_marks_job(hosted_env: FakeSupabase):
    from worker import run_remote_job as worker_mod

    ws_id = f"ws_{uuid.uuid4().hex[:10]}"
    job_id = "job_remotefail01"
    _seed_remote_workspace(hosted_env, ws_id, active_version="v1")
    hosted_env.add_workspace_row(ws_id, "org-remote", name="Remote Worker WS")
    hosted_env.tables["jobs"].append(_job_row(ws_id, job_id, version_tag="v2"))

    def failing_pipeline(workspace_id: str, jid: str, root: Path):
        wdir = root / workspace_id
        meta = json.loads((wdir / "workspace.json").read_text(encoding="utf-8"))
        meta["state"] = "ready"
        meta["last_error"] = "Not enough history to train a forecast."
        meta["updated_at"] = "2026-12-30T11:00:00Z"
        (wdir / "workspace.json").write_text(json.dumps(meta), encoding="utf-8")
        job = {
            "id": jid, "workspace_id": workspace_id, "state": "failed", "stage": "forecast",
            "progress": 40, "message": "Forecast failed", "error": "Not enough history to train a forecast.",
            "version": "v2", "finished_at": "2026-12-30T11:00:00Z",
        }
        (wdir / "jobs" / f"{jid}.json").write_text(json.dumps(job), encoding="utf-8")
        return {"returncode": 1, "cancelled": False, "timed_out": False, "job": job}

    code = worker_mod.run_remote_job(ws_id, job_id, "v2", pipeline_runner=failing_pipeline)
    assert code == 1
    keys = hosted_env.storage_keys("retailpulse-artifacts")
    assert f"workspaces/{ws_id}/versions/v1/artifacts/forecast.json" in keys
    assert not [k for k in keys if "/versions/v2/" in k]
    remote_meta = json.loads(hosted_env.storage["retailpulse-artifacts"][f"workspaces/{ws_id}/workspace.json"])
    assert remote_meta["active_version"] == "v1"
    assert "Not enough history" in remote_meta["last_error"]
    row = next(j for j in hosted_env.tables["jobs"] if j["id"] == job_id)
    assert row["state"] == "failed" and row["stage"] == "forecast"
    assert "Not enough history" in row["error_message"]
    assert row["error_stage"] == "forecast"
    ws_row = hosted_env.workspace_row(ws_id)
    assert ws_row["state"] in ("ready", "ready_with_warnings")


def test_remote_worker_skips_cancelled_job(hosted_env: FakeSupabase):
    from worker import run_remote_job as worker_mod

    ws_id = f"ws_{uuid.uuid4().hex[:10]}"
    job_id = "job_remotecancel"
    _seed_remote_workspace(hosted_env, ws_id, active_version="v1")
    hosted_env.add_workspace_row(ws_id, "org-remote", name="Remote Worker WS")
    hosted_env.tables["jobs"].append(_job_row(ws_id, job_id, state="cancelling"))

    called = {"pipeline": False}

    def should_not_run(workspace_id, jid, root):  # pragma: no cover - must not run
        called["pipeline"] = True
        return {"returncode": 0, "cancelled": False, "timed_out": False, "job": {}}

    code = worker_mod.run_remote_job(ws_id, job_id, "v2", pipeline_runner=should_not_run)
    assert code == 1 and called["pipeline"] is False
    row = next(j for j in hosted_env.tables["jobs"] if j["id"] == job_id)
    assert row["state"] == "cancelled"
    assert row["finished_at"]


# ---------------------------------------------------------------------------
# Hosted auth recovery: forgot/reset/resend/refresh
# ---------------------------------------------------------------------------
def test_forgot_password_and_resend_are_generic_and_call_provider(auth_env: FakeSupabase):
    client = TestClient(main.app)
    r = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert r.status_code == 200
    assert "If an account exists" in r.json()["message"]
    assert any(p == "/auth/v1/recover" for _, p, _, _ in auth_env.auth_events)

    r2 = client.post("/api/auth/resend-confirmation", json={"email": "pending@example.com"})
    assert r2.status_code == 200
    resend = [e for e in auth_env.auth_events if e[1] == "/auth/v1/resend"]
    assert resend and resend[0][3] == {"type": "signup", "email": "pending@example.com"}

    assert client.post("/api/auth/forgot-password", json={"email": "not-an-email"}).status_code == 422


def test_reset_password_with_token_hash_and_pkce_code(auth_env: FakeSupabase):
    client = TestClient(main.app)
    auth_env.add_user("reset@example.com", "old-password", "user-reset")
    auth_env.recovery_hashes["hash-abc"] = "user-reset"

    r = client.post("/api/auth/reset-password", json={
        "password": "new-password", "token_hash": "hash-abc", "type": "recovery",
    })
    assert r.status_code == 200, r.text
    assert r.json()["authenticated"] is True and r.json()["user"]["email"] == "reset@example.com"
    assert "sb-access-token" in r.cookies and "sb-refresh-token" in r.cookies
    assert auth_env.users["reset@example.com"]["password"] == "new-password"
    assert auth_env.users["reset@example.com"]["password"] != "old-password"

    # Old password no longer works; the new one does.
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"email": "reset@example.com", "password": "old-password"}).status_code == 401
    ok = client.post("/api/auth/login", json={"email": "reset@example.com", "password": "new-password"})
    assert ok.status_code == 200 and ok.json()["authenticated"] is True

    # PKCE code path.
    auth_env.pkce_codes["code-123"] = "user-reset"
    client.cookies.clear()
    r2 = client.post("/api/auth/reset-password", json={"password": "third-password", "code": "code-123"})
    assert r2.status_code == 200, r2.text
    assert auth_env.users["reset@example.com"]["password"] == "third-password"

    # Invalid/missing recovery material is rejected.
    client.cookies.clear()
    assert client.post("/api/auth/reset-password", json={"password": "x-password"}).status_code == 400
    assert client.post("/api/auth/reset-password", json={"password": "x-password", "code": "bad"}).status_code == 401
    assert client.post("/api/auth/reset-password", json={"password": "x-password", "token_hash": "bad"}).status_code in (400, 401)


def test_reset_password_with_recovery_access_token_and_refresh_flow(auth_env: FakeSupabase):
    client = TestClient(main.app)
    auth_env.add_user("recover@example.com", "old-password", "user-recover")
    tok = auth_env.token_for("user-recover")
    rtok = auth_env.refresh_for(tok)
    r = client.post("/api/auth/reset-password", json={
        "password": "recovered-password", "access_token": tok, "refresh_token": rtok,
    })
    assert r.status_code == 200, r.text
    assert auth_env.users["recover@example.com"]["password"] == "recovered-password"
    assert "sb-refresh-token" in r.cookies

    # /api/auth/me transparently refreshes an expired access cookie using the refresh cookie.
    client.cookies.clear()
    client.cookies.set("sb-refresh-token", rtok)
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["authenticated"] is True and me.json()["user"]["email"] == "recover@example.com"
    assert "sb-access-token" in me.cookies

    # Explicit refresh endpoint works and rejects bad refresh tokens.
    client.cookies.clear()
    client.cookies.set("sb-refresh-token", rtok)
    refreshed = client.post("/api/auth/refresh")
    assert refreshed.status_code == 200 and refreshed.json()["authenticated"] is True
    client.cookies.clear()
    client.cookies.set("sb-refresh-token", "rtok-invalid")
    bad = client.post("/api/auth/refresh")
    assert bad.status_code == 401

    # Logout clears both cookies.
    client.cookies.set("sb-access-token", tok)
    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    set_cookie = out.headers.get("set-cookie", "")
    assert "sb-access-token" in set_cookie and "sb-refresh-token" in set_cookie


# ---------------------------------------------------------------------------
# Health probes, security headers, CSRF origin check
# ---------------------------------------------------------------------------
def test_healthz_readyz_and_security_headers(hosted_env: FakeSupabase):
    client = TestClient(main.app)
    h = client.get("/api/healthz")
    assert h.status_code == 200 and h.json()["status"] == "ok"
    csp = h.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert h.headers.get("x-content-type-options") == "nosniff"
    assert h.headers.get("x-frame-options") == "DENY"
    assert h.headers.get("cache-control") == "no-store"

    ready = client.get("/api/readyz")
    assert ready.status_code == 200, ready.text
    body = ready.json()
    assert body["status"] == "ok"
    assert body["checks"]["jobs"]["ok"] is True
    assert body["checks"]["storage"]["ok"] is True
    assert body["checks"]["database"]["ok"] is True

    hosted_env.fail_storage = True
    assert client.get("/api/readyz").status_code == 503
    hosted_env.fail_storage = False
    hosted_env.fail_all_db = True
    assert client.get("/api/readyz").status_code == 503


def test_hosted_csrf_origin_check_and_docs_hidden(auth_env: FakeSupabase):
    auth_env.add_user("csrf@example.com", "secret123", "user-csrf")
    client = TestClient(main.app)
    client.cookies.set("sb-access-token", auth_env.token_for("user-csrf"))

    evil = client.post("/api/auth/logout", headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403 and "Cross-origin" in evil.json()["detail"]
    preflightish = client.post(
        "/api/workspaces/uploads", headers={"Origin": "null"},
    )
    assert preflightish.status_code == 403
    # Same-origin browser request is accepted.
    ok = client.post("/api/auth/logout", headers={"Origin": "http://testserver"})
    assert ok.status_code == 200
    # Non-browser clients without Origin keep working (existing tests/API users).
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
