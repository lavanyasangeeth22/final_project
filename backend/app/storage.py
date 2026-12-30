"""Storage adapter for RetailPulse Phase 2 (local disk or Supabase Storage REST).

Uses only Python stdlib HTTP for Supabase Storage so Vercel's Python function
bundle stays well under the 500 MB Hobby limit without extra SDK dependencies.

Env configuration:
    RP_STORAGE_MODE=local | supabase   (default: local)
    SUPABASE_URL                       (required when RP_STORAGE_MODE=supabase)
    SUPABASE_SERVICE_ROLE_KEY          (required on server/worker for private buckets)
    RP_STORAGE_BUCKET_UPLOADS          (default: retailpulse-uploads)
    RP_STORAGE_BUCKET_ARTIFACTS        (default: retailpulse-artifacts)
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Protocol

try:  # imported as app.storage by the API, or as a top-level module by scripts
    from . import workspaces as ws
except ImportError:  # pragma: no cover
    import workspaces as ws

DEFAULT_UPLOADS_BUCKET = "retailpulse-uploads"
DEFAULT_ARTIFACTS_BUCKET = "retailpulse-artifacts"
MAX_SUPABASE_FILE_BYTES = 50 * 1024 * 1024  # Supabase Free Storage cap (50 MB)


class StorageError(RuntimeError):
    """Raised when a storage read/write/delete fails."""


def _sanitize_key(key: str) -> str:
    """Normalise an object key and reject traversal or absolute paths."""
    raw = str(key or "").replace("\\", "/").lstrip("/")
    if not raw or "\x00" in raw:
        raise StorageError("Invalid storage key.")
    parts = [p for p in PurePosixPath(raw).parts if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise StorageError(f"Unsafe storage key rejected: {key!r}")
    return "/".join(parts)


class StorageBackend(Protocol):
    mode: str

    def put_bytes(self, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> str: ...
    def get_bytes(self, bucket: str, key: str) -> bytes: ...
    def exists(self, bucket: str, key: str) -> bool: ...
    def delete(self, bucket: str, key: str) -> None: ...
    def list_keys(self, bucket: str, prefix: str = "", *, limit: int | None = None) -> list[str]: ...


class LocalStorageBackend:
    """Filesystem-backed storage rooted under ``RP_WORKSPACES_ROOT`` (dev/CI default)."""

    mode = "local"

    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or ws.WORKSPACES_ROOT).resolve()

    def _path(self, bucket: str, key: str) -> Path:
        safe_bucket = _sanitize_key(bucket)
        safe_key = _sanitize_key(key)
        target = (self.root / "_buckets" / safe_bucket / safe_key).resolve()
        if not str(target).startswith(str(self.root)):
            raise StorageError("Path escapes storage root.")
        return target

    def put_bytes(self, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        target = self._path(bucket, key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        return f"{_sanitize_key(bucket)}/{_sanitize_key(key)}"

    def get_bytes(self, bucket: str, key: str) -> bytes:
        target = self._path(bucket, key)
        if not target.is_file():
            raise FileNotFoundError(f"Object not found: {bucket}/{key}")
        return target.read_bytes()

    def exists(self, bucket: str, key: str) -> bool:
        return self._path(bucket, key).is_file()

    def delete(self, bucket: str, key: str) -> None:
        target = self._path(bucket, key)
        if target.is_file():
            target.unlink()

    def list_keys(self, bucket: str, prefix: str = "", *, limit: int | None = None) -> list[str]:
        root = self._path(bucket, "_root_").parent
        if not root.is_dir():
            return []
        clean = str(prefix or "").replace("\\", "/").strip("/")
        base = root / clean if clean else root
        if base.is_file():
            return [clean]
        if not base.is_dir():
            return []
        keys: list[str] = []
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            keys.append(rel)
            if limit is not None and len(keys) >= limit:
                break
        return keys


class SupabaseStorageBackend:
    """Supabase Storage REST adapter (service-role key, private buckets)."""

    mode = "supabase"

    def __init__(
        self,
        url: str | None = None,
        service_role_key: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = (url or os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
        self.service_key = (service_role_key or os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
        self.timeout = timeout
        if not self.base_url or not self.service_key:
            raise StorageError(
                "RP_STORAGE_MODE=supabase requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY."
            )

    def _object_url(self, bucket: str, key: str) -> str:
        b = urllib.parse.quote(_sanitize_key(bucket), safe="")
        k = urllib.parse.quote(_sanitize_key(key), safe="/")
        return f"{self.base_url}/storage/v1/object/{b}/{k}"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self.service_key}",
            "apikey": self.service_key,
        }
        if extra:
            h.update(extra)
        return h

    def put_bytes(self, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        if len(data) > MAX_SUPABASE_FILE_BYTES:
            raise StorageError(
                f"Object exceeds the 50 MB Supabase Free Storage limit ({len(data):,} bytes)."
            )
        req = urllib.request.Request(
            self._object_url(bucket, key),
            data=data,
            method="POST",
            headers=self._headers({"Content-Type": content_type, "x-upsert": "true"}),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:200]
            raise StorageError(f"Supabase upload failed (HTTP {exc.code}): {detail}") from None
        return f"{_sanitize_key(bucket)}/{_sanitize_key(key)}"

    def get_bytes(self, bucket: str, key: str) -> bytes:
        req = urllib.request.Request(
            self._object_url(bucket, key),
            method="GET",
            headers=self._headers(),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                raise FileNotFoundError(f"Object not found: {bucket}/{key}") from None
            detail = exc.read().decode("utf-8", errors="replace")[:200]
            raise StorageError(f"Supabase download failed (HTTP {exc.code}): {detail}") from None

    def exists(self, bucket: str, key: str) -> bool:
        req = urllib.request.Request(
            self._object_url(bucket, key),
            method="HEAD",
            headers=self._headers(),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout):
                return True
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                return False
            raise StorageError(f"Supabase HEAD failed (HTTP {exc.code})") from None

    def delete(self, bucket: str, key: str) -> None:
        safe_bucket = urllib.parse.quote(_sanitize_key(bucket), safe="")
        safe_key = _sanitize_key(key)
        req = urllib.request.Request(
            f"{self.base_url}/storage/v1/object/{safe_bucket}",
            data=json.dumps({"prefixes": [safe_key]}).encode("utf-8"),
            method="DELETE",
            headers=self._headers({"Content-Type": "application/json"}),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                return
            detail = exc.read().decode("utf-8", errors="replace")[:200]
            raise StorageError(f"Supabase delete failed (HTTP {exc.code}): {detail}") from None

    def list_keys(self, bucket: str, prefix: str = "", *, limit: int | None = None) -> list[str]:
        """Recursively list object keys beneath ``prefix`` using Supabase's list API."""
        safe_bucket = urllib.parse.quote(_sanitize_key(bucket), safe="")
        clean = str(prefix or "").replace("\\", "/").strip("/")
        url = f"{self.base_url}/storage/v1/object/list/{safe_bucket}"
        keys: list[str] = []
        pending: list[str] = [clean]
        seen_folders: set[str] = set()
        while pending:
            folder = pending.pop(0)
            if folder in seen_folders:
                continue
            seen_folders.add(folder)
            offset = 0
            while True:
                body = {
                    "prefix": folder,
                    "limit": 1000,
                    "offset": offset,
                    "sortBy": {"column": "name", "order": "asc"},
                }
                req = urllib.request.Request(
                    url, data=json.dumps(body).encode("utf-8"), method="POST",
                    headers=self._headers({"Content-Type": "application/json"}),
                )
                try:
                    with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                        entries = json.loads(resp.read().decode("utf-8") or "[]")
                except urllib.error.HTTPError as exc:
                    if exc.code in (400, 404):
                        entries = []
                    else:
                        detail = exc.read().decode("utf-8", errors="replace")[:200]
                        raise StorageError(f"Supabase list failed (HTTP {exc.code}): {detail}") from None
                except Exception as exc:  # noqa: BLE001
                    raise StorageError(f"Supabase list unreachable: {type(exc).__name__}") from None
                if not isinstance(entries, list) or not entries:
                    break
                for entry in entries:
                    name = str((entry or {}).get("name") or "").strip("/")
                    if not name:
                        continue
                    full = f"{folder}/{name}" if folder else name
                    # Supabase returns folder placeholders with id/metadata set to null.
                    is_folder = entry.get("id") is None and entry.get("metadata") is None
                    if is_folder:
                        pending.append(full)
                    else:
                        keys.append(full)
                        if limit is not None and len(keys) >= limit:
                            return keys
                if len(entries) < 1000:
                    break
                offset += len(entries)
        return keys


def get_storage() -> StorageBackend:
    """Return the configured storage backend (defaults to local filesystem)."""
    mode = (os.environ.get("RP_STORAGE_MODE") or "local").strip().lower()
    if mode == "local":
        return LocalStorageBackend()
    if mode == "supabase":
        return SupabaseStorageBackend()
    raise StorageError(f"Unsupported RP_STORAGE_MODE={mode!r}. Use 'local' or 'supabase'.")
