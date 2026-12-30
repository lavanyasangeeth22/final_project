"""Hosted persistence helpers: mirror workspace + staging files to Supabase Storage.

Local disk stays the working cache for the API and the worker, while Supabase Storage
(private buckets) is the durable source of truth when ``RP_STORAGE_MODE=supabase``.
Every helper is a no-op in the default ``local`` mode so Phase 1 behaviour and tests
are untouched.

Key layout (both buckets are private; the API/worker use the service-role key):
    retailpulse-artifacts/workspaces/<workspace_id>/workspace.json
    retailpulse-artifacts/workspaces/<workspace_id>/source/normalized.parquet
    retailpulse-artifacts/workspaces/<workspace_id>/versions/<version>/...
    retailpulse-artifacts/workspaces/<workspace_id>/jobs/<job_id>.json|.log
    retailpulse-uploads/staging/<upload_id>/original.<ext>|meta.json
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from pathlib import Path
from typing import Iterable

try:  # imported as app.hosted by the API, or as a top-level module by scripts
    from . import storage as storage_mod
    from . import workspaces as ws
except ImportError:  # pragma: no cover
    import storage as storage_mod
    import workspaces as ws

_LOCK = threading.RLock()


def storage_mode() -> str:
    return (os.environ.get("RP_STORAGE_MODE") or "local").strip().lower()


def hosted_storage_enabled() -> bool:
    return storage_mode() == "supabase"


def artifacts_bucket() -> str:
    return (os.environ.get("RP_STORAGE_BUCKET_ARTIFACTS") or storage_mod.DEFAULT_ARTIFACTS_BUCKET).strip()


def uploads_bucket() -> str:
    return (os.environ.get("RP_STORAGE_BUCKET_UPLOADS") or storage_mod.DEFAULT_UPLOADS_BUCKET).strip()


def workspace_prefix(ws_id: str) -> str:
    return f"workspaces/{ws_id}"


def staging_prefix(upload_id: str) -> str:
    return f"staging/{upload_id}"


def _client() -> storage_mod.StorageBackend:
    return storage_mod.get_storage()


def _content_type(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".json"):
        return "application/json"
    if lower.endswith(".parquet"):
        return "application/octet-stream"
    if lower.endswith(".log") or lower.endswith(".txt"):
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".hydrate.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _local_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*") if p.is_file())


def _download_prefix(bucket: str, prefix: str, dest_root: Path) -> int:
    client = _client()
    keys = client.list_keys(bucket, prefix.rstrip("/") + "/")
    count = 0
    base = prefix.rstrip("/") + "/"
    for key in keys:
        rel = key[len(base):] if key.startswith(base) else key
        if not rel:
            continue
        data = client.get_bytes(bucket, key)
        _write_atomic(dest_root / rel, data)
        count += 1
    return count


def _upload_keys(bucket: str, root: Path, prefix: str, files: list[Path]) -> None:
    client = _client()
    base = prefix.rstrip("/")
    # Publish workspace.json / meta.json last so readers never observe a new
    # updated_at before the version/artifact files it references are uploaded.
    ordered = sorted(files, key=lambda p: (p.name in ("workspace.json", "meta.json"), str(p)))
    for path in ordered:
        rel = path.relative_to(root).as_posix()
        client.put_bytes(bucket, f"{base}/{rel}", path.read_bytes(), _content_type(path.name))


def hydrate_workspace(ws_id: str, force: bool = False) -> bool:
    """Download a workspace bundle from Supabase Storage into the local cache when stale."""
    if not hosted_storage_enabled() or ws_id == ws.DEMO_ID or not ws.WORKSPACE_ID_RE.match(ws_id or ""):
        return False
    with _LOCK:
        client = _client()
        bucket = artifacts_bucket()
        prefix = workspace_prefix(ws_id)
        meta_key = f"{prefix}/workspace.json"
        try:
            remote_meta_raw = client.get_bytes(bucket, meta_key)
        except FileNotFoundError:
            return False
        try:
            remote_meta = json.loads(remote_meta_raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            return False

        wdir = ws.workspace_dir(ws_id)
        local_meta_path = wdir / "workspace.json"
        if not force and local_meta_path.is_file():
            try:
                local_meta = ws.read_json(local_meta_path)
            except Exception:  # noqa: BLE001
                local_meta = {}
            same_meta = (
                local_meta.get("updated_at") == remote_meta.get("updated_at")
                and local_meta.get("state") == remote_meta.get("state")
                and local_meta.get("active_version") == remote_meta.get("active_version")
                and local_meta.get("active_job_id") == remote_meta.get("active_job_id")
            )
            active = remote_meta.get("active_version")
            files_ok = True
            if active and active != "demo":
                processed = wdir / "versions" / str(active) / "processed"
                artifacts = wdir / "versions" / str(active) / "artifacts"
                files_ok = processed.is_dir() and artifacts.is_dir()
            if same_meta and files_ok:
                return False

        keys = client.list_keys(bucket, prefix + "/")
        if not keys:
            return False
        if wdir.exists():
            # Replace the cached copy atomically enough for serverless request lifetimes.
            shutil.rmtree(wdir, ignore_errors=True)
        wdir.mkdir(parents=True, exist_ok=True)
        _download_prefix(bucket, prefix, wdir)
        # Always make sure workspace.json came from bytes we already fetched.
        _write_atomic(wdir / "workspace.json", remote_meta_raw)
        ws.invalidate_cache(ws_id)
        return True


def ensure_workspace_local(ws_id: str) -> bool:
    return hydrate_workspace(ws_id)


def list_remote_workspace_ids() -> list[str]:
    if not hosted_storage_enabled():
        return []
    try:
        keys = _client().list_keys(artifacts_bucket(), "workspaces/", limit=10000)
    except Exception:  # noqa: BLE001
        return []
    ids: set[str] = set()
    for key in keys:
        parts = key.split("/")
        if len(parts) >= 3 and parts[0] == "workspaces" and ws.WORKSPACE_ID_RE.match(parts[1]):
            ids.add(parts[1])
    return sorted(ids)


def _scoped_rel_paths(ws_id: str, scopes: Iterable[str]) -> list[Path]:
    wdir = ws.workspace_dir(ws_id)
    files: list[Path] = []
    for scope in scopes:
        if scope == "meta":
            p = wdir / "workspace.json"
            if p.is_file():
                files.append(p)
        elif scope in ("source", "jobs", "versions"):
            files.extend(_local_files(wdir / scope))
    return files


def publish_workspace(ws_id: str, scopes: Iterable[str] = ("meta",), *, delete_missing: bool = False) -> bool:
    """Upload selected workspace files to Supabase Storage (no-op in local mode)."""
    if not hosted_storage_enabled() or ws_id == ws.DEMO_ID or not ws.WORKSPACE_ID_RE.match(ws_id or ""):
        return False
    with _LOCK:
        files = _scoped_rel_paths(ws_id, scopes)
        if not files and not delete_missing:
            return False
        wdir = ws.workspace_dir(ws_id)
        bucket = artifacts_bucket()
        prefix = workspace_prefix(ws_id)
        _upload_keys(bucket, wdir, prefix, files)
        if delete_missing:
            keep = {f.relative_to(wdir).as_posix() for f in files}
            client = _client()
            for key in client.list_keys(bucket, prefix + "/"):
                rel = key[len(prefix) + 1:] if key.startswith(prefix + "/") else ""
                if rel and rel not in keep:
                    client.delete(bucket, key)
        return True


def publish_workspace_full(ws_id: str) -> bool:
    """Upload the complete workspace bundle (versions included) and delete stale objects."""
    if not hosted_storage_enabled() or ws_id == ws.DEMO_ID or not ws.WORKSPACE_ID_RE.match(ws_id or ""):
        return False
    return publish_workspace(ws_id, ("meta", "source", "jobs", "versions"), delete_missing=True)


def delete_workspace_objects(ws_id: str) -> int:
    if not hosted_storage_enabled() or not ws.WORKSPACE_ID_RE.match(ws_id or ""):
        return 0
    client = _client()
    bucket = artifacts_bucket()
    prefix = workspace_prefix(ws_id)
    keys = client.list_keys(bucket, prefix + "/")
    for key in keys:
        client.delete(bucket, key)
    return len(keys)


# ---------------------------------------------------------------------------
# Staged uploads (retailpulse-uploads bucket)
# ---------------------------------------------------------------------------
def hydrate_staging(upload_id: str, force: bool = False) -> bool:
    if not hosted_storage_enabled() or not ws.UPLOAD_ID_RE.match(upload_id or ""):
        return False
    with _LOCK:
        sdir = ws.STAGING_ROOT / upload_id
        if not force and (sdir / "meta.json").is_file():
            return False
        bucket = uploads_bucket()
        prefix = staging_prefix(upload_id)
        client = _client()
        keys = client.list_keys(bucket, prefix + "/")
        if not keys:
            return False
        sdir.mkdir(parents=True, exist_ok=True)
        _download_prefix(bucket, prefix, sdir)
        return True


def ensure_staging_local(upload_id: str) -> bool:
    return hydrate_staging(upload_id)


def publish_staging(upload_id: str) -> bool:
    if not hosted_storage_enabled() or not ws.UPLOAD_ID_RE.match(upload_id or ""):
        return False
    with _LOCK:
        sdir = ws.STAGING_ROOT / upload_id
        files = _local_files(sdir)
        if not files:
            return False
        _upload_keys(uploads_bucket(), sdir, staging_prefix(upload_id), files)
        return True


def delete_staging_objects(upload_id: str) -> int:
    if not hosted_storage_enabled() or not ws.UPLOAD_ID_RE.match(upload_id or ""):
        return 0
    client = _client()
    bucket = uploads_bucket()
    prefix = staging_prefix(upload_id)
    keys = client.list_keys(bucket, prefix + "/")
    for key in keys:
        client.delete(bucket, key)
    return len(keys)


def storage_ready() -> dict[str, str]:
    """Lightweight readiness probe for /api/readyz (never leaks bucket contents)."""
    mode = storage_mode()
    if mode == "local":
        root = ws.WORKSPACES_ROOT
        try:
            root.mkdir(parents=True, exist_ok=True)
            probe = root / ".ready_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return {"ok": "true", "mode": "local"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": "false", "mode": "local", "error": type(exc).__name__}
    try:
        _client().list_keys(artifacts_bucket(), "workspaces/", limit=1)
        return {"ok": "true", "mode": mode}
    except Exception as exc:  # noqa: BLE001
        return {"ok": "false", "mode": mode, "error": type(exc).__name__}
