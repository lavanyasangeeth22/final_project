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

import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

try:  # imported as app.jobs by the API, or as a top-level module by scripts
    from . import workspaces as ws
except ImportError:  # pragma: no cover
    import workspaces as ws

ROOT = ws.ROOT
RUNNER = ROOT / "backend" / "pipeline" / "run_workspace.py"
STAGES = [
    "queued", "validating", "cleaning", "features", "forecast", "segments",
    "churn_clv", "elasticity", "finalizing", "done",
]
ACTIVE_STATES = ("queued", "running")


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


def create_job(ws_id: str, version: str) -> dict[str, Any]:
    job_id = new_job_id()
    now = ws.now_iso()
    job = {
        "id": job_id,
        "workspace_id": ws_id,
        "state": "queued",
        "stage": "queued",
        "progress": 0,
        "message": "Queued — waiting for an analysis slot",
        "error": None,
        "error_stage": None,
        "version": version,
        "created_at": now,
        "started_at": None,
        "finished_at": None,
        "updated_at": now,
    }
    ws.jobs_dir(ws_id).mkdir(parents=True, exist_ok=True)
    ws.atomic_write_json(job_path(ws_id, job_id), job)
    return job


def read_job(ws_id: str, job_id: str) -> dict[str, Any]:
    path = job_path(ws_id, job_id)
    if not ws.wait_for_file(path):
        raise ws.WorkspaceNotFound(f"Job '{job_id}' was not found.")
    return ws.read_json(path)


def list_jobs(ws_id: str, limit: int = 10) -> list[dict[str, Any]]:
    ws.load_workspace(ws_id)  # 404 for unknown workspace
    if ws_id == ws.DEMO_ID:
        return []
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
    job = ws.read_json(path)
    job.update(fields)
    job["updated_at"] = ws.now_iso()
    ws.atomic_write_json(path, job)
    return job


def _fail_job_and_workspace(ws_id: str, job_id: str, stage: str | None, message: str) -> None:
    """Mark a dead/queued/interrupted job failed and repair workspace state."""
    try:
        job = read_job(ws_id, job_id)
    except ws.WorkspaceNotFound:
        return
    if job.get("state") in ("succeeded", "failed"):
        return
    job_stage = stage or job.get("stage") or "queued"
    job.update({
        "state": "failed", "stage": job_stage, "message": message, "error": message,
        "error_stage": job_stage if job_stage not in ("queued", "done") else None,
        "finished_at": ws.now_iso(), "updated_at": ws.now_iso(),
    })
    ws.atomic_write_json(job_path(ws_id, job_id), job)
    try:
        meta = ws.load_workspace(ws_id)
    except ws.WorkspaceNotFound:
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


def enqueue_job(ws_id: str, job_id: str) -> None:
    MANAGER.enqueue(ws_id, job_id)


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
