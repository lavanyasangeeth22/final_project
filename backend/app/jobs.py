"""RetailPulse Phase 1 - background job store + single-node subprocess scheduler.

* Job records live in ``data/workspaces/<ws>/jobs/<job_id>.json`` and are written
  atomically by the runner.  The API only creates the initial ``queued`` record and
  launches the runner through :class:`JobManager`.
* One active job per workspace is enforced by the API; globally at most
  ``RP_MAX_CONCURRENT_JOBS`` (default 1) runner subprocesses execute at once, the
  rest wait in an in-memory FIFO queue (queued jobs that were waiting when the
  process dies are failed on restart, as documented in the Phase 1 spec).
* Logs go to ``jobs/<job_id>.log`` and are never returned raw by the API.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:  # imported as app.jobs by the API, or as a top-level module by scripts
    from . import db
    from . import hosted
    from . import workspaces as ws
except ImportError:  # pragma: no cover
    import db
    import hosted
    import workspaces as ws

ROOT = ws.ROOT
RUNNER = ROOT / "backend" / "pipeline" / "run_workspace.py"
STAGES = [
    "queued", "validating", "cleaning", "features", "forecast", "segments",
    "churn_clv", "elasticity", "finalizing", "done",
]
ACTIVE_STATES = ("queued", "running")
ACTIVE_JOB_STATES = ("queued", "running", "cancelling")
TERMINAL_STATES = ("succeeded", "failed", "cancelled")


def jobs_mode() -> str:
    mode = (os.environ.get("RP_JOB_MODE") or "local").strip().lower()
    if mode in ("github", "durable", "postgres"):
        return "github"
    return "local"


def durable_jobs_enabled() -> bool:
    """True when Supabase Postgres + GitHub Actions own the job queue (hosted mode)."""
    return jobs_mode() == "github"


def _now_iso() -> str:
    return ws.now_iso()


def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        text = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _row_to_job(row: dict[str, Any]) -> dict[str, Any]:
    """Map a public.jobs Postgres row onto the Phase 1 job JSON shape."""
    state = str(row.get("state") or "queued")
    stage = str(row.get("stage") or state or "queued")
    result = row.get("result_json")
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except Exception:  # noqa: BLE001
            result = None
    if result == {} or result == []:
        result = None
    job = {
        "id": str(row.get("id") or ""),
        "workspace_id": str(row.get("workspace_id") or ""),
        "state": state,
        "stage": stage,
        "progress": int(row.get("progress_pct") or 0),
        "message": row.get("message") or "",
        "error": row.get("error_message"),
        "error_stage": row.get("error_stage") or (stage if state == "failed" else None),
        "version": row.get("version_tag"),
        "created_at": row.get("queued_at"),
        "started_at": row.get("started_at"),
        "finished_at": row.get("finished_at"),
        "updated_at": row.get("updated_at") or row.get("finished_at") or row.get("started_at") or row.get("queued_at"),
        "attempts": int(row.get("attempts") or 0),
        "max_attempts": int(row.get("max_attempts") or 2),
    }
    if row.get("github_run_id"):
        job["github_run_id"] = row.get("github_run_id")
    if result is not None:
        job["result"] = result
    return job


def _job_fields_to_db(fields: dict[str, Any]) -> dict[str, Any]:
    mapping = {
        "state": "state",
        "stage": "stage",
        "progress": "progress_pct",
        "message": "message",
        "error": "error_message",
        "error_stage": "error_stage",
        "version": "version_tag",
        "started_at": "started_at",
        "finished_at": "finished_at",
        "github_run_id": "github_run_id",
        "attempts": "attempts",
        "max_attempts": "max_attempts",
        "result": "result_json",
        "updated_at": "updated_at",
    }
    out: dict[str, Any] = {}
    for key, value in fields.items():
        col = mapping.get(key)
        if col is None:
            continue
        if col == "progress_pct" and value is not None:
            value = int(max(0, min(100, int(value))))
        out[col] = value
    return out


def _sync_workspace_db(meta: dict[str, Any]) -> None:
    if not durable_jobs_enabled():
        return
    try:
        db.update_workspace_row(str(meta.get("id")), {
            "state": meta.get("state"),
            "name": meta.get("name"),
            "config_json": meta.get("config") or {},
            "trained_config_json": meta.get("trained_config") or {},
            "mapping_json": meta.get("mapping") or {},
            "source_json": meta.get("source") or {},
        })
    except Exception:  # noqa: BLE001
        pass


def sync_workspace_state(meta: dict[str, Any]) -> None:
    """Mirror workspace metadata/state into ``public.workspaces`` when durable jobs are enabled."""
    _sync_workspace_db(meta)


def _max_concurrent() -> int:
    try:
        return max(1, min(4, int(os.environ.get("RP_MAX_CONCURRENT_JOBS", "1"))))
    except ValueError:
        return 1


def _timeout_s() -> float:
    try:
        return max(10.0, float(os.environ.get("RP_JOB_TIMEOUT_S", "1800")))
    except ValueError:
        return 1800.0


def new_job_id() -> str:
    return "job_" + secrets.token_hex(6)


def job_path(ws_id: str, job_id: str) -> Path:
    safe = "".join(c for c in str(job_id) if c.isalnum() or c == "_")
    if safe != job_id or not safe.startswith("job_"):
        raise ws.WorkspaceNotFound(f"Job '{job_id}' was not found.")
    return ws.jobs_dir(ws_id) / f"{safe}.json"


def public_job(job: dict[str, Any]) -> dict[str, Any]:
    out = {
        k: job.get(k)
        for k in (
            "id", "workspace_id", "state", "stage", "progress", "message", "error",
            "error_stage", "version", "created_at", "started_at", "finished_at", "updated_at",
        )
    }
    if job.get("result") is not None:
        out["result"] = job["result"]
    return out


def create_job(ws_id: str, version: str, created_by: str | None = None) -> dict[str, Any]:
    job_id = new_job_id()
    now = ws.now_iso()
    message = "Queued — waiting for a remote analysis worker" if durable_jobs_enabled() else "Queued — waiting for an analysis slot"
    job = {
        "id": job_id,
        "workspace_id": ws_id,
        "state": "queued",
        "stage": "queued",
        "progress": 0,
        "message": message,
        "error": None,
        "error_stage": None,
        "version": version,
        "created_at": now,
        "started_at": None,
        "finished_at": None,
        "updated_at": now,
        "attempts": 0,
        "max_attempts": 2,
    }
    if durable_jobs_enabled():
        db.create_job_row(job, created_by=created_by)
    ws.jobs_dir(ws_id).mkdir(parents=True, exist_ok=True)
    ws.atomic_write_json(job_path(ws_id, job_id), job)
    return job


def read_job(ws_id: str, job_id: str) -> dict[str, Any]:
    # Validate job id format before any DB lookup.
    job_path(ws_id, job_id)
    if durable_jobs_enabled():
        row = db.get_job_row(job_id, ws_id)
        if row:
            return _row_to_job(row)
    path = job_path(ws_id, job_id)
    if not ws.wait_for_file(path):
        raise ws.WorkspaceNotFound(f"Job '{job_id}' was not found.")
    return ws.read_json(path)


def list_jobs(ws_id: str, limit: int = 10) -> list[dict[str, Any]]:
    ws.load_workspace(ws_id)  # 404 for unknown workspace
    if ws_id == ws.DEMO_ID:
        return []
    if durable_jobs_enabled():
        rows = db.list_job_rows(ws_id, limit=limit)
        return [public_job(_row_to_job(r)) for r in rows[:limit]]
    d = ws.jobs_dir(ws_id)
    if not d.exists():
        return []
    jobs: list[dict[str, Any]] = []
    for p in d.glob("job_*.json"):
        try:
            jobs.append(public_job(ws.read_json(p)))
        except Exception:  # noqa: BLE001
            continue
    jobs.sort(key=lambda j: (j.get("created_at") or "", j.get("id") or ""), reverse=True)
    return jobs[:limit]


def active_job(ws_id: str) -> dict[str, Any] | None:
    if ws_id == ws.DEMO_ID:
        return None
    if durable_jobs_enabled():
        ws.load_workspace(ws_id)  # 404 for unknown workspace
        for row in db.list_job_rows(ws_id, limit=20):
            job = _row_to_job(row)
            if job.get("state") in ACTIVE_JOB_STATES:
                return job
        return None
    meta = ws.load_workspace(ws_id)
    jid = meta.get("active_job_id")
    if jid:
        try:
            job = read_job(ws_id, jid)
            if job.get("state") in ACTIVE_STATES:
                return job
        except ws.WorkspaceNotFound:
            pass
    d = ws.jobs_dir(ws_id)
    if d.exists():
        for p in sorted(d.glob("job_*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                job = ws.read_json(p)
            except Exception:  # noqa: BLE001
                continue
            if job.get("state") in ACTIVE_STATES:
                return job
    return None


def update_job(ws_id: str, job_id: str, **fields: Any) -> dict[str, Any]:
    path = job_path(ws_id, job_id)
    job: dict[str, Any] | None = None
    if ws.wait_for_file(path):
        job = ws.read_json(path)
        job.update(fields)
        job["updated_at"] = _now_iso()
        ws.atomic_write_json(path, job)
    if durable_jobs_enabled():
        db.update_job_row(job_id, _job_fields_to_db(fields))
        if job is None:
            row = db.get_job_row(job_id, ws_id)
            if not row:
                raise ws.WorkspaceNotFound(f"Job '{job_id}' was not found.")
            return _row_to_job(row)
    if job is None:
        raise ws.WorkspaceNotFound(f"Job '{job_id}' was not found.")
    return job


def _fail_job_and_workspace(ws_id: str, job_id: str, stage: str | None, message: str) -> None:
    """Mark a dead/queued/interrupted job failed and repair workspace state."""
    job: dict[str, Any] | None = None
    path = job_path(ws_id, job_id)
    if ws.wait_for_file(path):
        try:
            job = ws.read_json(path)
        except Exception:  # noqa: BLE001
            job = None
    db_row: dict[str, Any] | None = None
    if durable_jobs_enabled():
        try:
            db_row = db.get_job_row(job_id, ws_id)
        except Exception:  # noqa: BLE001
            db_row = None
    state = (job or {}).get("state") or (db_row or {}).get("state")
    if state in TERMINAL_STATES:
        return
    job_stage = stage or (job or {}).get("stage") or (db_row or {}).get("stage") or "queued"
    now = _now_iso()
    if job is not None:
        job.update({
            "state": "failed", "stage": job_stage, "message": message, "error": message,
            "error_stage": job_stage if job_stage not in ("queued", "done") else None,
            "finished_at": now, "updated_at": now,
        })
        ws.atomic_write_json(path, job)
    if durable_jobs_enabled():
        try:
            db.update_job_row(job_id, {
                "state": "failed", "stage": job_stage, "message": message,
                "error_message": message, "error_stage": job_stage if job_stage not in ("queued", "done") else None,
                "finished_at": now,
            })
        except Exception:  # noqa: BLE001
            pass
    if job is None and db_row is None and not path.exists():
        return
    try:
        meta = ws.load_workspace(ws_id)
    except ws.WorkspaceNotFound:
        return
    except Exception:  # noqa: BLE001
        return
    if meta.get("active_job_id") in (job_id, None) and meta.get("state") in ("queued", "running"):
        meta["active_job_id"] = None if meta.get("active_job_id") == job_id else meta.get("active_job_id")
        meta["last_job_id"] = job_id
        meta["last_error"] = message
        meta["last_failed_job_id"] = job_id
        if meta.get("active_version"):
            meta["state"] = ws.compute_ready_state(meta.get("manifest") or {})
        else:
            meta["state"] = "failed"
        ws.save_workspace(meta)
        ws.invalidate_cache(ws_id)
        try:
            hosted.publish_workspace(ws_id, ("meta", "jobs"))
        except Exception:  # noqa: BLE001
            pass
        _sync_workspace_db(meta)


class JobManager:
    """Launches runner subprocesses with bounded global concurrency."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._queue: deque[tuple[str, str]] = deque()
        self._running: dict[str, subprocess.Popen[bytes]] = {}
        self._worker: threading.Thread | None = None

    def enqueue(self, ws_id: str, job_id: str) -> None:
        with self._lock:
            self._queue.append((ws_id, job_id))
            self._kick_locked()

    def _kick_locked(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._worker_loop, name="rp-job-manager", daemon=True)
        self._worker.start()

    def _launch(self, ws_id: str, job_id: str) -> subprocess.Popen[bytes]:
        log_path = ws.jobs_dir(ws_id) / f"{job_id}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(RUNNER), "--workspace", ws_id, "--job", job_id]
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUNBUFFERED", "1")
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with open(log_path, "ab") as log:
            header = f"\n===== {ws.now_iso()} job {job_id} workspace {ws_id} =====\n".encode("utf-8")
            log.write(header)
            log.flush()
            proc = subprocess.Popen(
                cmd, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                env=env, creationflags=creationflags,
            )
        return proc

    def _worker_loop(self) -> None:
        while True:
            with self._lock:
                if not self._queue or len(self._running) >= _max_concurrent():
                    if not self._queue:
                        self._worker = None
                        return
                    # capacity is full: wait briefly for a slot to free up
                else:
                    ws_id, job_id = self._queue.popleft()
                    try:
                        proc = self._launch(ws_id, job_id)
                    except Exception as exc:  # noqa: BLE001
                        _fail_job_and_workspace(
                            ws_id, job_id, "queued",
                            f"Could not start the analysis process: {type(exc).__name__}. Check the server log.",
                        )
                        continue
                    self._running[job_id] = proc
                    threading.Thread(
                        target=self._watch, args=(ws_id, job_id, proc),
                        name=f"rp-job-watch-{job_id}", daemon=True,
                    ).start()
            time.sleep(0.05)

    def _watch(self, ws_id: str, job_id: str, proc: subprocess.Popen[bytes]) -> None:
        timeout = _timeout_s()
        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=10)
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            pass
        finally:
            with self._lock:
                self._running.pop(job_id, None)
        try:
            if timed_out:
                _fail_job_and_workspace(
                    ws_id, job_id, None,
                    f"Analysis timed out after {int(timeout)} seconds. Try a smaller file or rerun the analysis.",
                )
                return
            try:
                job = read_job(ws_id, job_id)
            except ws.WorkspaceNotFound:
                return
            if job.get("state") not in ("succeeded", "failed"):
                code = proc.returncode
                _fail_job_and_workspace(
                    ws_id, job_id, None,
                    f"The analysis process stopped unexpectedly (exit code {code}). Rerun the analysis; the job log has details.",
                )
        except Exception:  # noqa: BLE001
            pass

    def active_count(self) -> int:
        with self._lock:
            return len(self._running)

    def wait_idle(self, timeout: float = 60.0) -> bool:
        """Wait until the in-memory queue and all launched runners finish (tests/scripts)."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                busy = bool(self._queue) or bool(self._running)
                worker = self._worker
            if worker is not None and worker.is_alive():
                busy = True
            if not busy:
                return True
            time.sleep(0.1)
        return False


MANAGER = JobManager()


def github_dispatch_config() -> tuple[str, str]:
    token = (os.environ.get("RP_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    repo = (os.environ.get("RP_GITHUB_REPOSITORY") or os.environ.get("GITHUB_REPOSITORY") or "").strip()
    return token, repo


def github_dispatch_configured() -> bool:
    token, repo = github_dispatch_config()
    return bool(token and repo and "/" in repo)


def dispatch_github_workflow(job: dict[str, Any], meta: dict[str, Any] | None = None) -> None:
    """Trigger ``train-workspace.yml`` via the GitHub Actions workflow_dispatch API."""
    token, repo = github_dispatch_config()
    if not token or "/" not in repo:
        raise RuntimeError("GitHub workflow dispatch is not configured (GITHUB_TOKEN and GITHUB_REPOSITORY are required).")
    ref = (os.environ.get("RP_GITHUB_REF") or "main").strip() or "main"
    workflow = (os.environ.get("RP_GITHUB_WORKFLOW") or "train-workspace.yml").strip() or "train-workspace.yml"
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{urllib.parse.quote(workflow)}/dispatches"
    payload = {
        "ref": ref,
        "inputs": {
            "workspace_id": str(job.get("workspace_id") or ""),
            "job_id": str(job.get("id") or ""),
            "version_tag": str(job.get("version") or "v1"),
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "RetailPulse-API",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"GitHub workflow dispatch failed (HTTP {exc.code}).") from None
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"GitHub workflow dispatch unreachable ({type(exc).__name__}).") from None


def enqueue_job(ws_id: str, job_id: str) -> None:
    if not durable_jobs_enabled():
        MANAGER.enqueue(ws_id, job_id)
        return
    try:
        meta = ws.load_workspace(ws_id)
        job = read_job(ws_id, job_id)
        # Make sure the worker can download the canonical order lines + job record before dispatch.
        hosted.publish_workspace(ws_id, ("meta", "source", "jobs"))
        dispatch_github_workflow(job, meta)
    except Exception as exc:  # noqa: BLE001
        print(f"[queue] dispatch failed for {job_id}: {type(exc).__name__}: {str(exc)[:180]}", flush=True)
        _fail_job_and_workspace(
            ws_id, job_id, "queued",
            "Could not start the remote analysis worker. Check the GitHub dispatch settings and retry.",
        )


def cancel_job(ws_id: str, job_id: str) -> dict[str, Any]:
    """Cancel a queued/running job and restore the workspace to its previous safe state."""
    job = read_job(ws_id, job_id)
    if job.get("state") in ("succeeded", "failed"):
        raise ws.WorkspaceConflict(
            "This analysis has already finished and cannot be cancelled.",
            workspace=ws_id, job_id=job_id,
        )
    if job.get("state") == "cancelled":
        return job
    now = _now_iso()
    fields: dict[str, Any] = {
        "state": "cancelled",
        "stage": job.get("stage") or "queued",
        "message": "Analysis cancelled.",
        "error": None,
        "finished_at": now,
    }
    path = job_path(ws_id, job_id)
    if ws.wait_for_file(path):
        local = ws.read_json(path)
        local.update(fields)
        local["updated_at"] = now
        ws.atomic_write_json(path, local)
    if durable_jobs_enabled():
        db.update_job_row(job_id, _job_fields_to_db(fields))
    try:
        meta = ws.load_workspace(ws_id)
    except ws.WorkspaceError:
        meta = None
    if meta is not None and meta.get("active_job_id") in (job_id, None):
        if meta.get("active_job_id") == job_id:
            meta["active_job_id"] = None
        meta["last_job_id"] = job_id
        meta["last_job_id"] = job_id
        meta["last_error"] = "Analysis cancelled."
        if meta.get("active_version"):
            meta["state"] = ws.compute_ready_state(meta.get("manifest") or {})
        else:
            meta["state"] = "failed"
            meta["last_failed_job_id"] = job_id
        ws.save_workspace(meta)
        ws.invalidate_cache(ws_id)
        hosted.publish_workspace(ws_id, ("meta", "jobs"))
        _sync_workspace_db(meta)
    try:
        return read_job(ws_id, job_id)
    except ws.WorkspaceError:
        out = dict(job)
        out.update(fields)
        out["updated_at"] = now
        return out


def worker_callback(payload: dict[str, Any]) -> dict[str, Any]:
    """Apply a worker callback payload (already authenticated by the route) to the job row."""
    job_id = str(payload.get("job_id") or payload.get("id") or "").strip()
    if not job_id.startswith("job_"):
        raise ValueError("Invalid job id.")
    fields: dict[str, Any] = {}
    for key in ("state", "stage", "progress", "message", "error", "error_stage", "version", "started_at", "finished_at", "github_run_id", "attempts"):
        if key in payload and payload[key] is not None:
            fields[key] = payload[key]
    if "result" in payload and payload["result"] is not None:
        fields["result"] = payload["result"]
    if not fields:
        raise ValueError("No job fields supplied.")
    if durable_jobs_enabled():
        db.update_job_row(job_id, _job_fields_to_db(fields))
    ws_id = str(payload.get("workspace_id") or "").strip()
    if ws_id and ws.WORKSPACE_ID_RE.match(ws_id):
        try:
            ws.invalidate_cache(ws_id)
        except Exception:  # noqa: BLE001
            pass
    return {"ok": True, "job_id": job_id}


def recover_stale_durable_jobs() -> list[str]:
    """Fail Postgres-tracked jobs that no worker has updated within the stale window."""
    if not durable_jobs_enabled():
        return []
    try:
        minutes = float(os.environ.get("RP_JOB_STALE_MINUTES", "45"))
    except ValueError:
        minutes = 45.0
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max(0.0, minutes))
    try:
        rows = db.list_job_rows_by_state(("queued", "running", "cancelling"), limit=200)
    except Exception:  # noqa: BLE001
        return []
    failed: list[str] = []
    for row in rows:
        ref = _parse_iso(row.get("updated_at") or row.get("started_at") or row.get("queued_at"))
        if ref is not None and ref > cutoff:
            continue
        job_id = str(row.get("id") or "")
        ws_id = str(row.get("workspace_id") or "")
        if not job_id or not ws_id:
            continue
        _fail_job_and_workspace(
            ws_id, job_id, row.get("stage") or "queued",
            "The remote analysis worker stopped responding. Rerun the analysis.",
        )
        failed.append(job_id)
    return failed


# ---------------------------------------------------------------------------
# Startup recovery + staging cleanup
# ---------------------------------------------------------------------------
def cleanup_staging(max_age_hours: float = 24.0) -> list[str]:
    removed: list[str] = []
    root = ws.STAGING_ROOT
    if not root.exists():
        return removed
    cutoff = time.time() - max_age_hours * 3600
    for p in root.iterdir():
        if not p.is_dir():
            continue
        try:
            mtime = p.stat().st_mtime
            if mtime < cutoff:
                shutil.rmtree(p, ignore_errors=True)
                removed.append(p.name)
        except OSError:
            continue
    return removed


def startup_recovery() -> dict[str, Any]:
    """Fail jobs left queued/running by a previous server process; clean stale staging."""
    if durable_jobs_enabled():
        failed_durable = recover_stale_durable_jobs()
        return {"failed_jobs": failed_durable, "staging_removed": cleanup_staging(24.0)}
    failed: list[str] = []
    message = "Interrupted by server restart — rerun the analysis."
    if ws.WORKSPACES_ROOT.exists():
        for wdir in sorted(ws.WORKSPACES_ROOT.iterdir()):
            if not wdir.is_dir() or wdir.name == "staging" or not ws.WORKSPACE_ID_RE.match(wdir.name):
                continue
            ws_id = wdir.name
            jdir = wdir / "jobs"
            if jdir.is_dir():
                for jp in sorted(jdir.glob("job_*.json")):
                    try:
                        job = ws.read_json(jp)
                    except Exception:  # noqa: BLE001
                        continue
                    if job.get("state") in ACTIVE_STATES:
                        _fail_job_and_workspace(ws_id, job["id"], job.get("stage"), message)
                        failed.append(job["id"])
            # A workspace record stuck in queued/running with no live job is repaired too.
            try:
                meta = ws.load_workspace(ws_id)
            except ws.WorkspaceNotFound:
                continue
            if meta.get("state") in ("queued", "running"):
                meta["active_job_id"] = None
                if meta.get("active_version"):
                    meta["state"] = ws.compute_ready_state(meta.get("manifest") or {})
                else:
                    meta["state"] = "failed"
                    meta["last_error"] = meta.get("last_error") or message
                ws.save_workspace(meta)
                ws.invalidate_cache(ws_id)
    removed = cleanup_staging(24.0)
    return {"failed_jobs": failed, "staging_removed": removed}
