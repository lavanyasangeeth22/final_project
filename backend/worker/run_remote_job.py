"""RetailPulse Phase 2 M3 - remote ML worker entry point (GitHub Actions).

The Vercel API never trains models. It persists the workspace bundle to Supabase
Storage, inserts/updates a row in ``public.jobs`` and dispatches
``.github/workflows/train-workspace.yml``. This worker:

1. claims the queued job row (state running, attempts + 1),
2. downloads ``workspaces/<ws_id>/`` from ``retailpulse-artifacts`` into a temp dir,
3. runs the existing Phase 1 pipeline (``backend/pipeline/run_workspace.py``) while
   syncing progress to Postgres and honouring cancellation,
4. publishes the new immutable version + updated workspace metadata back to Storage
   (``workspace.json`` last, so readers never see a dangling active_version),
5. updates the version + workspace + job rows in Postgres and optionally calls back.

Usage (workflow or manual)::

    python backend/worker/run_remote_job.py --workspace ws_... --job job_... --version v1
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app import db  # noqa: E402
from app import storage as storage_mod  # noqa: E402

DEFAULT_ARTIFACTS_BUCKET = "retailpulse-artifacts"
META_NAMES = {"workspace.json"}
DEFAULT_TIMEOUT_S = 1800.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _artifacts_bucket() -> str:
    return (os.environ.get("RP_STORAGE_BUCKET_ARTIFACTS") or DEFAULT_ARTIFACTS_BUCKET).strip()


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".worker.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(path)


def _content_type(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".json"):
        return "application/json"
    if lower.endswith(".log") or lower.endswith(".txt"):
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


def _download_workspace(storage: storage_mod.StorageBackend, bucket: str, ws_id: str, wdir: Path) -> int:
    prefix = f"workspaces/{ws_id}"
    keys = storage.list_keys(bucket, prefix + "/")
    count = 0
    for key in keys:
        rel = key[len(prefix) + 1:] if key.startswith(prefix + "/") else ""
        if not rel:
            continue
        data = storage.get_bytes(bucket, key)
        target = (wdir / rel).resolve()
        if not str(target).startswith(str(wdir.resolve())):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".dl.tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        count += 1
    return count


def _local_files(wdir: Path, include_versions: bool = True) -> list[Path]:
    files: list[Path] = []
    for path in sorted(wdir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(wdir).as_posix()
        if not include_versions and rel.startswith("versions/"):
            continue
        if rel.endswith(".tmp"):
            continue
        files.append(path)
    return files


def _upload_workspace(
    storage: storage_mod.StorageBackend,
    bucket: str,
    ws_id: str,
    wdir: Path,
    *,
    include_versions: bool = True,
    delete_missing: bool = True,
) -> int:
    prefix = f"workspaces/{ws_id}"
    files = _local_files(wdir, include_versions=include_versions)
    keep = {p.relative_to(wdir).as_posix() for p in files}
    uploaded = 0
    # workspace.json goes last: its updated_at/active_version is the commit marker readers use.
    for path in sorted(files, key=lambda p: (p.relative_to(wdir).as_posix() == "workspace.json", str(p))):
        rel = path.relative_to(wdir).as_posix()
        storage.put_bytes(bucket, f"{prefix}/{rel}", path.read_bytes(), _content_type(path.name))
        uploaded += 1
    if delete_missing and include_versions:
        for key in storage.list_keys(bucket, prefix + "/"):
            rel = key[len(prefix) + 1:] if key.startswith(prefix + "/") else ""
            if rel and rel not in keep:
                storage.delete(bucket, key)
    return uploaded


def _ready_state(manifest: dict[str, Any] | None) -> str:
    for entry in (manifest or {}).values():
        if not isinstance(entry, dict):
            continue
        if not entry.get("available", False) or entry.get("warnings") or entry.get("low_confidence"):
            return "ready_with_warnings"
    return "ready"


def _repair_local_workspace(wdir: Path, job_id: str, message: str) -> None:
    meta = _read_json(wdir / "workspace.json") or {}
    meta["active_job_id"] = None if meta.get("active_job_id") == job_id else meta.get("active_job_id")
    meta["last_job_id"] = job_id
    meta["last_error"] = message
    meta["last_failed_job_id"] = job_id
    meta["state"] = _ready_state(meta.get("manifest")) if meta.get("active_version") else "failed"
    meta["updated_at"] = _now_iso()
    _write_json(wdir / "workspace.json", meta)


def _notify_callback(job_id: str, workspace_id: str, state: str) -> None:
    url = (os.environ.get("RP_WORKER_CALLBACK_URL") or "").strip()
    secret = (os.environ.get("RP_WORKER_SECRET") or "").strip()
    if not url or not secret:
        return
    req = urllib.request.Request(
        url.rstrip("/") + "/api/internal/jobs/callback",
        data=json.dumps({"job_id": job_id, "workspace_id": workspace_id, "state": state}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "X-RP-Worker-Token": secret},
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except Exception:  # noqa: BLE001
        pass


def execute_pipeline(
    workspace_id: str,
    job_id: str,
    root: Path,
    *,
    poll_interval: float | None = None,
) -> dict[str, Any]:
    """Run the existing pipeline subprocess while mirroring progress to Postgres.

    Returns ``{"returncode", "cancelled", "timed_out", "job"}``. Tests monkeypatch
    this function to simulate pipeline completion quickly.
    """
    interval = poll_interval if poll_interval is not None else float(os.environ.get("RP_WORKER_POLL_S", "0.5"))
    try:
        timeout_s = max(10.0, float(os.environ.get("RP_JOB_TIMEOUT_S", str(DEFAULT_TIMEOUT_S))))
    except ValueError:
        timeout_s = DEFAULT_TIMEOUT_S
    job_path = root / workspace_id / "jobs" / f"{job_id}.json"
    env = dict(os.environ)
    env["RP_WORKSPACES_ROOT"] = str(root)
    # The worker already hydrated `root` from Storage and publishes after exit;
    # keep the child pipeline strictly local so `ws.load_workspace` never re-hydrates/wipes `versions/`.
    env["RP_STORAGE_MODE"] = "local"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUNBUFFERED", "1")
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "backend" / "pipeline" / "run_workspace.py"),
         "--workspace", workspace_id, "--job", job_id],
        cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env=env,
    )
    started = time.time()
    last_sig: tuple[Any, ...] | None = None
    last_sync = 0.0
    cancelled = False
    timed_out = False
    while proc.poll() is None:
        now = time.time()
        local = _read_json(job_path) or {}
        sig = (local.get("state"), local.get("stage"), local.get("progress"), local.get("message"), local.get("error"))
        if sig != last_sig or now - last_sync >= 2.0:
            try:
                db.update_job_row(job_id, {
                    "stage": local.get("stage") or "validating",
                    "progress_pct": int(local.get("progress") or 0),
                    "message": local.get("message") or "",
                })
            except Exception:  # noqa: BLE001
                pass
            last_sig = sig
            last_sync = now
        try:
            row = db.get_job_row(job_id, workspace_id)
            if row and row.get("state") in ("cancelling", "cancelled"):
                cancelled = True
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:  # noqa: BLE001
                    try:
                        proc.kill()
                    except OSError:
                        pass
                break
        except Exception:  # noqa: BLE001
            pass
        if now - started > timeout_s:
            timed_out = True
            try:
                proc.kill()
            except OSError:
                pass
            break
        time.sleep(max(0.05, interval))
    try:
        output = proc.communicate(timeout=10)[0] or b""
    except Exception:  # noqa: BLE001
        output = b""
    local = _read_json(job_path) or {}
    return {
        "returncode": proc.returncode if proc.returncode is not None else 1,
        "cancelled": cancelled,
        "timed_out": timed_out,
        "job": local,
        "output_tail": output.decode("utf-8", errors="replace")[-1500:],
    }


def _mark_cancelled(job_id: str, local: dict[str, Any]) -> None:
    now = _now_iso()
    fields: dict[str, Any] = {
        "state": "cancelled", "stage": local.get("stage") or "queued",
        "message": "Analysis cancelled.", "error_message": None,
        "finished_at": now,
    }
    if local.get("progress") is not None:
        fields["progress_pct"] = int(local.get("progress") or 0)
    db.update_job_row(job_id, fields)


def _mark_failed(
    job_id: str,
    workspace_id: str,
    local: dict[str, Any],
    message: str,
    stage: str | None = None,
    *,
    workspace_state: str = "failed",
) -> None:
    now = _now_iso()
    fields: dict[str, Any] = {
        "state": "failed", "stage": stage or local.get("stage") or "queued",
        "message": message, "error_message": message, "error_stage": stage or local.get("error_stage") or local.get("stage"),
        "finished_at": now,
    }
    db.update_job_row(job_id, fields)
    try:
        db.update_workspace_row(workspace_id, {"state": workspace_state or "failed"})
    except Exception:  # noqa: BLE001
        pass
    _notify_callback(job_id, workspace_id, "failed")


def run_remote_job(
    workspace_id: str,
    job_id: str,
    version: str | None = None,
    *,
    storage: storage_mod.StorageBackend | None = None,
    pipeline_runner: Callable[..., dict[str, Any]] | None = None,
) -> int:
    """Claim + execute + publish one hosted pipeline job. Returns a process exit code."""
    if not workspace_id.startswith("ws_") or not job_id.startswith("job_"):
        print("[worker] invalid workspace or job id", flush=True)
        return 2
    now = _now_iso()
    try:
        row = db.get_job_row(job_id, workspace_id)
        if not row:
            print(f"[worker] job row {job_id} not found", flush=True)
            return 2
        if row.get("state") in ("cancelling", "cancelled"):
            _mark_cancelled(job_id, {"stage": row.get("stage"), "progress": row.get("progress_pct")})
            return 1
        if row.get("state") in ("succeeded", "failed"):
            print(f"[worker] job {job_id} already terminal ({row.get('state')})", flush=True)
            return 1
        tag = version or row.get("version_tag") or "v1"
        attempts = int(row.get("attempts") or 0) + 1
        db.update_job_row(job_id, {
            "state": "running", "stage": "downloading", "progress_pct": 5,
            "message": "Downloading workspace from storage", "attempts": attempts,
            "started_at": row.get("started_at") or now,
        })
        storage = storage or storage_mod.SupabaseStorageBackend()
        bucket = _artifacts_bucket()
        runner = pipeline_runner or execute_pipeline
        with tempfile.TemporaryDirectory(prefix="rp_remote_worker_") as td:
            root = Path(td)
            wdir = root / workspace_id
            try:
                _download_workspace(storage, bucket, workspace_id, wdir)
            except Exception as exc:  # noqa: BLE001
                message = f"Could not download the workspace from storage ({type(exc).__name__}). Rerun the analysis."
                _mark_failed(job_id, workspace_id, {"stage": "downloading"}, message, stage="downloading")
                print(f"[worker] {message}", flush=True)
                return 1
            meta = _read_json(wdir / "workspace.json")
            if not meta:
                message = "The stored workspace metadata is missing. Upload the dataset again."
                _mark_failed(job_id, workspace_id, {"stage": "downloading"}, message, stage="downloading")
                return 1
            jobs_dir = wdir / "jobs"
            jobs_dir.mkdir(parents=True, exist_ok=True)
            job_path = jobs_dir / f"{job_id}.json"
            if not job_path.is_file():
                _write_json(job_path, {
                    "id": job_id, "workspace_id": workspace_id, "version": tag,
                    "state": "queued", "stage": "queued", "progress": 0,
                })
            result = runner(workspace_id, job_id, root)
            local = result.get("job") or _read_json(job_path) or {}
            cancelled = bool(result.get("cancelled"))
            timed_out = bool(result.get("timed_out"))
            # If the API cancelled the job while the pipeline was finishing, do not publish.
            try:
                fresh_row = db.get_job_row(job_id, workspace_id) or {}
            except Exception:  # noqa: BLE001
                fresh_row = row
            if cancelled or fresh_row.get("state") in ("cancelling", "cancelled"):
                _mark_cancelled(job_id, local)
                print(f"[worker] job {job_id} cancelled; previous version kept", flush=True)
                return 1

            succeeded = (not timed_out) and result.get("returncode") == 0 and local.get("state") == "succeeded"
            if succeeded:
                # Publish all files first (workspace.json last), then advance DB state.
                uploaded = _upload_workspace(storage, bucket, workspace_id, wdir, include_versions=True, delete_missing=True)
                fresh_meta = _read_json(wdir / "workspace.json") or meta
                active = fresh_meta.get("active_version") or local.get("version") or tag
                version_row = None
                try:
                    version_row = db.upsert_workspace_version(
                        workspace_id=workspace_id,
                        version_tag=str(active),
                        storage_prefix=f"workspaces/{workspace_id}/versions/{active}",
                        manifest_json=fresh_meta.get("manifest") or {},
                        counts_json=fresh_meta.get("counts") or {},
                        windows_json=fresh_meta.get("windows") or {},
                        quality_json=fresh_meta.get("quality") or {},
                        categories_json=fresh_meta.get("categories") or [],
                    )
                except Exception as exc:  # noqa: BLE001
                    print(f"[worker] version row upsert skipped: {type(exc).__name__}", flush=True)
                try:
                    ws_fields: dict[str, Any] = {
                        "state": fresh_meta.get("state") or "ready",
                        "config_json": fresh_meta.get("config") or {},
                        "trained_config_json": fresh_meta.get("trained_config") or {},
                    }
                    if version_row and version_row.get("id"):
                        ws_fields["active_version_id"] = version_row["id"]
                    db.update_workspace_row(workspace_id, ws_fields)
                except Exception:  # noqa: BLE001
                    pass
                db.update_job_row(job_id, {
                    "state": "succeeded", "stage": "done", "progress_pct": 100,
                    "message": local.get("message") or "Analysis complete — workspace is ready",
                    "error_message": None, "error_stage": None, "version_tag": str(active),
                    "finished_at": local.get("finished_at") or _now_iso(),
                    "result_json": local.get("result") or {},
                })
                _notify_callback(job_id, workspace_id, "succeeded")
                print(f"[worker] published {workspace_id} {active} ({uploaded} files)", flush=True)
                return 0

            # Failure path: keep the previous active version, only publish meta/jobs/source.
            stage = local.get("stage") or "queued"
            if timed_out:
                message = f"Analysis timed out after {int(float(os.environ.get('RP_JOB_TIMEOUT_S', DEFAULT_TIMEOUT_S)))} seconds. Try a smaller file or rerun the analysis."
                _repair_local_workspace(wdir, job_id, message)
                stage = local.get("stage") or "queued"
            else:
                message = local.get("error") or local.get("message") or f"The analysis worker stopped unexpectedly (exit code {result.get('returncode')})."
            failed_state = "failed"
            try:
                # Drop incomplete failed version directories before mirroring metadata back.
                versions_dir = wdir / "versions"
                failed_dir = versions_dir / str(tag)
                if failed_dir.is_dir():
                    import shutil
                    shutil.rmtree(failed_dir, ignore_errors=True)
                _upload_workspace(storage, bucket, workspace_id, wdir, include_versions=False, delete_missing=False)
                failed_meta = _read_json(wdir / "workspace.json") or meta
                if failed_meta.get("active_version"):
                    candidate_state = str(failed_meta.get("state") or "")
                    failed_state = candidate_state if candidate_state in ("ready", "ready_with_warnings") else _ready_state(failed_meta.get("manifest"))
                else:
                    failed_state = "failed"
            except Exception as exc:  # noqa: BLE001
                print(f"[worker] could not publish failure metadata: {type(exc).__name__}", flush=True)
            _mark_failed(
                job_id, workspace_id, local, message,
                stage=stage if stage not in ("queued", "done") else None,
                workspace_state=failed_state,
            )
            print(f"[worker] FAILED at {stage}: {message}", flush=True)
            return 1
    except Exception as exc:  # noqa: BLE001
        message = f"The remote analysis worker failed ({type(exc).__name__}). Rerun the analysis."
        print(f"[worker] {message}", flush=True)
        try:
            row = db.get_job_row(job_id, workspace_id) or {}
            if row.get("state") not in ("succeeded", "failed", "cancelled"):
                db.update_job_row(job_id, {
                    "state": "failed", "stage": row.get("stage") or "queued",
                    "message": message, "error_message": message,
                    "finished_at": _now_iso(),
                })
        except Exception:  # noqa: BLE001
            pass
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a RetailPulse hosted workspace job")
    parser.add_argument("--workspace", default=os.environ.get("WORKSPACE_ID"))
    parser.add_argument("--job", default=os.environ.get("JOB_ID"))
    parser.add_argument("--version", default=os.environ.get("VERSION_TAG"))
    args = parser.parse_args()
    if not args.workspace or not args.job:
        parser.error("--workspace and --job are required")
    raise SystemExit(run_remote_job(args.workspace, args.job, args.version))


if __name__ == "__main__":
    main()
