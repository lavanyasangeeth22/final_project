"""RetailPulse Phase 1 - workspace store, version resolver and artifact cache.

Workspaces are local data partitions (not an authorization boundary).  The built-in
``demo`` workspace is read-only and maps onto the committed ``data/processed`` and
``backend/artifacts`` directories.  User workspaces live under ``data/workspaces``
(git-ignored) with this layout::

    data/workspaces/
      staging/<upload_id>/                  staged upload while the wizard is open
      <workspace_id>/
        workspace.json                      metadata, config, manifest, state
        source/normalized.parquet           canonical order lines for reruns
        source/normalize_report.json        upload quality report
        versions/<version>/processed/*      pipeline step 1 outputs
        versions/<version>/artifacts/*      pipeline step 2 outputs
        jobs/<job_id>.json / .log           background job state + log

Every artifact read goes through :func:`resolve_version` so API handlers never
touch hard-coded paths, and caches are keyed by ``(workspace_id, version, name)``.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
# Tests (and isolated deployments) can relocate user workspaces with RP_WORKSPACES_ROOT.
# On Vercel serverless functions, /var/task is read-only so default the local cache to /tmp.
# Child pipeline subprocesses inherit the environment, so they resolve the same directory.
_default_workspaces_root = (
    Path(tempfile.gettempdir()) / "retailpulse-workspaces"
    if os.environ.get("VERCEL")
    else (DATA / "workspaces")
)
WORKSPACES_ROOT = Path(os.environ.get("RP_WORKSPACES_ROOT") or _default_workspaces_root)
STAGING_ROOT = WORKSPACES_ROOT / "staging"
DEMO_ID = "demo"
DEMO_PROCESSED = DATA / "processed"
DEMO_ARTIFACTS = ROOT / "backend" / "artifacts"
KEEP_VERSIONS = 2

WORKSPACE_ID_RE = re.compile(r"^ws_[a-f0-9]{10}$")
UPLOAD_ID_RE = re.compile(r"^up_[a-f0-9]{12}$")
VERSION_RE = re.compile(r"^v\d+$")

MODULE_LABELS: dict[str, str] = {
    "overview": "Overview",
    "forecast": "Demand Forecast",
    "segments": "Customer Segments",
    "churn_clv": "Churn & CLV",
    "elasticity": "Pricing & Elasticity",
    "targeting": "Campaign Targeting",
    "insights": "Model Insights",
    "assistant": "Pulse AI",
}
CONDITIONAL_MODULES = ("forecast", "segments", "churn_clv", "elasticity", "targeting")

CURRENCIES: dict[str, dict[str, str]] = {
    "GBP": {"symbol": "£", "name": "British Pound"},
    "USD": {"symbol": "$", "name": "US Dollar"},
    "EUR": {"symbol": "€", "name": "Euro"},
    "AUD": {"symbol": "A$", "name": "Australian Dollar"},
    "CAD": {"symbol": "C$", "name": "Canadian Dollar"},
    "INR": {"symbol": "₹", "name": "Indian Rupee"},
    "SGD": {"symbol": "S$", "name": "Singapore Dollar"},
    "AED": {"symbol": "د.إ", "name": "UAE Dirham"},
    "ZAR": {"symbol": "R", "name": "South African Rand"},
    "JPY": {"symbol": "¥", "name": "Japanese Yen"},
    "CHF": {"symbol": "CHF ", "name": "Swiss Franc"},
    "SEK": {"symbol": "kr ", "name": "Swedish Krona"},
    "NZD": {"symbol": "NZ$", "name": "New Zealand Dollar"},
    "BRL": {"symbol": "R$", "name": "Brazilian Real"},
    "MXN": {"symbol": "MX$", "name": "Mexican Peso"},
    "PLN": {"symbol": "zł ", "name": "Polish Zloty"},
    "DKK": {"symbol": "kr ", "name": "Danish Krone"},
    "NOK": {"symbol": "kr ", "name": "Norwegian Krone"},
}

FORECAST_HORIZON_MIN = 4
FORECAST_HORIZON_MAX = 12
OUTCOME_MONTHS_ALLOWED = (6, 12)
MARGIN_MIN = 1.0
MARGIN_MAX = 95.0
SIM_HORIZON_MIN = 1.0
SIM_HORIZON_MAX = 52.0
RERUN_KEYS = ("forecast_horizon_weeks", "outcome_months", "remove_exact_duplicates", "return_prefix", "category_mode")

DEFAULT_CONFIG: dict[str, Any] = {
    "currency": "GBP",
    "currency_symbol": "£",
    "default_margin_pct": 35.0,
    "forecast_horizon_weeks": 8,
    "outcome_months": 12,
    "remove_exact_duplicates": True,
    "return_prefix": "",
    "category_mode": "auto",
    "default_horizon_weeks": 4.0,
}

DEMO_CONFIG: dict[str, Any] = {
    **DEFAULT_CONFIG,
    "return_prefix": "C",
    "category_mode": "classifier_demo",
}


# ---------------------------------------------------------------------------
# Errors (mapped to HTTP responses in main.py)
# ---------------------------------------------------------------------------
class WorkspaceError(Exception):
    status_code = 400
    code = "workspace_error"
    extra: dict[str, Any] = {}

    def __init__(self, message: str, **extra: Any):
        super().__init__(message)
        self.message = message
        self.extra = extra


class WorkspaceNotFound(WorkspaceError):
    status_code = 404
    code = "workspace_not_found"


class WorkspaceNotReady(WorkspaceError):
    status_code = 409
    code = "workspace_not_ready"


class WorkspaceReadonly(WorkspaceError):
    status_code = 403
    code = "workspace_readonly"


class WorkspaceConflict(WorkspaceError):
    status_code = 409
    code = "workspace_conflict"


class ModuleUnavailable(WorkspaceError):
    status_code = 409
    code = "module_unavailable"


class ConfigValidationError(WorkspaceError):
    status_code = 400
    code = "invalid_config"


# ---------------------------------------------------------------------------
# Small file / time helpers
# ---------------------------------------------------------------------------
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def wait_for_file(path: Path, attempts: int = 4, delay: float = 0.02) -> bool:
    """True if ``path`` is a file, re-checking briefly while its directory exists.

    On Windows a reader can momentarily see a missing/locked file while another
    process atomically replaces it (``os.replace``); a few short retries hide that.
    """
    path = Path(path)
    for i in range(attempts):
        if path.is_file():
            return True
        if not path.parent.is_dir():
            return False
        if i + 1 < attempts:
            time.sleep(delay * (i + 1))
    return False


def read_json(path: Path) -> Any:
    path = Path(path)
    last_exc: Exception | None = None
    for attempt in range(8):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (PermissionError, json.JSONDecodeError) as exc:
            # A concurrent atomic replace can briefly lock or defer the swap on Windows.
            last_exc = exc
            time.sleep(0.02 * (attempt + 1))
    raise last_exc  # type: ignore[misc]


def atomic_write_json(path: Path, obj: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False, default=str)
            f.flush()
            os.fsync(f.fileno())
        # On Windows os.replace fails with PermissionError while another process/thread
        # is reading the destination (e.g. the API polling a job record). Readers hold
        # the file for well under a millisecond, so retry briefly before giving up.
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.025 * (attempt + 1))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _module_entry(available: bool, reason: str | None = None) -> dict[str, Any]:
    return {"available": bool(available), "reason": None if available else (reason or "Not enough data for this module."), "warnings": [], "low_confidence": False}


def demo_manifest() -> dict[str, dict[str, Any]]:
    return {name: _module_entry(True) for name in MODULE_LABELS}


def manifest_warnings(manifest: dict[str, Any] | None) -> list[str]:
    manifest = manifest or {}
    out: list[str] = []
    for key in CONDITIONAL_MODULES:
        m = manifest.get(key) or {}
        if not m.get("available", False):
            out.append(f"{MODULE_LABELS[key]} unavailable: {m.get('reason') or 'not enough data'}")
        for w in m.get("warnings") or []:
            out.append(f"{MODULE_LABELS[key]}: {w}")
    return out


def compute_ready_state(manifest: dict[str, Any] | None) -> str:
    """'ready' when every module is available with no warnings, else 'ready_with_warnings'."""
    manifest = manifest or {}
    for key in MODULE_LABELS:
        m = manifest.get(key) or {}
        if not m.get("available", False):
            return "ready_with_warnings"
        if m.get("warnings") or m.get("low_confidence"):
            return "ready_with_warnings"
    return "ready"


def modules_summary(manifest: dict[str, Any] | None) -> dict[str, bool]:
    manifest = manifest or {}
    return {k: bool((manifest.get(k) or {}).get("available", False)) for k in MODULE_LABELS}


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
def is_valid_workspace_id(ws_id: str) -> bool:
    return bool(ws_id == DEMO_ID or WORKSPACE_ID_RE.match(ws_id or ""))


def workspace_dir(ws_id: str) -> Path:
    if not is_valid_workspace_id(ws_id) or ws_id == DEMO_ID:
        raise WorkspaceNotFound(f"Workspace '{ws_id}' was not found.")
    path = (WORKSPACES_ROOT / ws_id).resolve()
    if path.parent != WORKSPACES_ROOT.resolve():
        raise WorkspaceNotFound(f"Workspace '{ws_id}' was not found.")
    return path


def workspace_meta_path(ws_id: str) -> Path:
    return workspace_dir(ws_id) / "workspace.json"


def jobs_dir(ws_id: str) -> Path:
    return workspace_dir(ws_id) / "jobs"


def staging_dir(upload_id: str) -> Path:
    if not UPLOAD_ID_RE.match(upload_id or ""):
        raise WorkspaceNotFound("Upload not found or already used.")
    path = (STAGING_ROOT / upload_id).resolve()
    if path.parent != STAGING_ROOT.resolve():
        raise WorkspaceNotFound("Upload not found or already used.")
    return path


def version_dirs(ws_id: str, version: str) -> tuple[Path, Path]:
    base = workspace_dir(ws_id) / "versions" / version
    return base / "processed", base / "artifacts"


def new_workspace_id() -> str:
    ws_id = "ws_" + secrets.token_hex(5)
    while (WORKSPACES_ROOT / ws_id).exists():
        ws_id = "ws_" + secrets.token_hex(5)
    return ws_id


def next_version_name(ws_id: str) -> str:
    vdir = workspace_dir(ws_id) / "versions"
    nums = [int(p.name[1:]) for p in vdir.iterdir() if p.is_dir() and VERSION_RE.match(p.name)] if vdir.exists() else []
    return f"v{max(nums, default=0) + 1}"


def prune_versions(ws_id: str, active_version: str, keep: int = KEEP_VERSIONS) -> list[str]:
    """Keep the active version plus the newest other versions (default last 2 total)."""
    vroot = workspace_dir(ws_id) / "versions"
    if not vroot.exists():
        return []
    versions = sorted([p for p in vroot.iterdir() if p.is_dir() and VERSION_RE.match(p.name)], key=lambda p: int(p.name[1:]), reverse=True)
    keep_names = {active_version}
    for p in versions:
        if len(keep_names) >= keep:
            break
        keep_names.add(p.name)
    removed: list[str] = []
    for p in versions:
        if p.name not in keep_names:
            shutil.rmtree(p, ignore_errors=True)
            removed.append(p.name)
    return removed


# ---------------------------------------------------------------------------
# Config validation
# ---------------------------------------------------------------------------
def normalize_config(raw: Any, base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge/validate workspace config; raises ConfigValidationError with field errors."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigValidationError("Config must be an object.", errors={"config": "Config must be an object."})
    out: dict[str, Any] = dict(DEFAULT_CONFIG if base is None else base)
    errors: dict[str, str] = {}
    allowed = set(DEFAULT_CONFIG)
    for k in raw:
        if k not in allowed:
            errors[k] = f"Unknown setting '{k}'."
    for k in list(raw):
        if k in errors:
            continue
        v = raw[k]
        if k == "currency":
            code = str(v or "").strip().upper()
            if code not in CURRENCIES:
                errors[k] = f"Currency must be one of {', '.join(CURRENCIES)}."
            else:
                out["currency"] = code
                out["currency_symbol"] = CURRENCIES[code]["symbol"]
        elif k == "currency_symbol":
            continue  # always derived from currency
        elif k == "default_margin_pct":
            try:
                f = float(v)
            except (TypeError, ValueError):
                errors[k] = "Default margin must be a number between 1 and 95."
                continue
            if not (MARGIN_MIN <= f <= MARGIN_MAX):
                errors[k] = f"Default margin must be between {MARGIN_MIN:g} and {MARGIN_MAX:g}%."
            else:
                out[k] = round(f, 2)
        elif k == "forecast_horizon_weeks":
            try:
                n = int(v)
                if isinstance(v, bool) or float(v) != n:
                    raise ValueError
            except (TypeError, ValueError):
                errors[k] = "Forecast horizon must be a whole number of weeks."
                continue
            if not (FORECAST_HORIZON_MIN <= n <= FORECAST_HORIZON_MAX):
                errors[k] = f"Forecast horizon must be between {FORECAST_HORIZON_MIN} and {FORECAST_HORIZON_MAX} weeks."
            else:
                out[k] = n
        elif k == "outcome_months":
            try:
                n = int(v)
                if isinstance(v, bool) or float(v) != n:
                    raise ValueError
            except (TypeError, ValueError):
                errors[k] = "Outcome window must be 6 or 12 months."
                continue
            if n not in OUTCOME_MONTHS_ALLOWED:
                errors[k] = "Outcome window must be 6 or 12 months."
            else:
                out[k] = n
        elif k == "remove_exact_duplicates":
            if not isinstance(v, bool):
                errors[k] = "remove_exact_duplicates must be true or false."
            else:
                out[k] = v
        elif k == "return_prefix":
            s = "" if v is None else str(v).strip()
            if len(s) > 3 or (s and not re.fullmatch(r"[A-Za-z0-9]+", s)):
                errors[k] = "Return prefix must be 1-3 letters or digits (or blank for none)."
            else:
                out[k] = s.upper()
        elif k == "category_mode":
            s = str(v or "auto").strip()
            if s not in ("auto", "mapped", "classifier"):
                errors[k] = "Category mode must be auto."
            else:
                out[k] = s
        elif k == "default_horizon_weeks":
            try:
                f = float(v)
            except (TypeError, ValueError):
                errors[k] = "Simulator horizon must be a number between 1 and 52 weeks."
                continue
            if not (SIM_HORIZON_MIN <= f <= SIM_HORIZON_MAX):
                errors[k] = f"Simulator horizon must be between {SIM_HORIZON_MIN:g} and {SIM_HORIZON_MAX:g} weeks."
            else:
                out[k] = round(f, 1)
    if errors:
        first = next(iter(errors.values()))
        raise ConfigValidationError(first, errors=errors)
    out["currency_symbol"] = CURRENCIES[out["currency"]]["symbol"]
    return out


def training_config(config: dict[str, Any]) -> dict[str, Any]:
    """The subset of config that affects trained artifacts."""
    keys = ("currency",) + RERUN_KEYS
    return {k: config.get(k) for k in keys}


def needs_rerun(meta: dict[str, Any]) -> bool:
    if meta.get("kind") == "demo" or not meta.get("active_version"):
        return False
    trained = meta.get("trained_config") or {}
    desired = meta.get("config") or {}
    return any(trained.get(k) != desired.get(k) for k in training_config(desired))


# ---------------------------------------------------------------------------
# Workspace metadata
# ---------------------------------------------------------------------------
def demo_workspace() -> dict[str, Any]:
    manifest = demo_manifest()
    eda_path = DEMO_PROCESSED / "eda_summary.json"
    kpis: dict[str, Any] = {}
    counts: dict[str, Any] = {}
    if eda_path.exists():
        try:
            eda = read_json(eda_path)
            kpis = eda.get("kpis") or {}
            q = eda.get("quality") or {}
            counts = {
                "rows_raw": q.get("rows_raw"), "rows_clean": q.get("rows_clean"),
                "date_start": kpis.get("date_start"), "date_end": kpis.get("date_end"),
            }
        except Exception:  # noqa: BLE001
            pass
    return {
        "id": DEMO_ID,
        "name": "UCI Online Retail II",
        "kind": "demo",
        "readonly": True,
        "state": "ready",
        "created_at": None,
        "updated_at": None,
        "active_version": "demo",
        "latest_version": "demo",
        "active_job_id": None,
        "last_job_id": None,
        "last_error": None,
        "source": {
            "dataset_label": "UCI Online Retail II (built-in demo)",
            **(counts or {}),
        },
        "config": dict(DEMO_CONFIG),
        "mapping": None,
        "mapping_summary": None,
        "manifest": manifest,
        "windows": None,
        "categories": None,
        "counts": counts or None,
        "quality": None,
        "warnings": [],
        "trained_config": {k: dict(DEMO_CONFIG).get(k) for k in training_config(dict(DEMO_CONFIG))},
    }


def workspace_summary(meta: dict[str, Any]) -> dict[str, Any]:
    cfg = meta.get("config") or {}
    manifest = meta.get("manifest") or {}
    return {
        "id": meta["id"],
        "name": meta.get("name") or meta["id"],
        "kind": meta.get("kind", "uploaded"),
        "readonly": bool(meta.get("readonly", False)),
        "state": meta.get("state", "draft"),
        "currency": cfg.get("currency", "GBP"),
        "currency_symbol": cfg.get("currency_symbol", "£"),
        "created_at": meta.get("created_at"),
        "updated_at": meta.get("updated_at"),
        "active_version": meta.get("active_version"),
        "modules_summary": modules_summary(manifest),
        "warnings": manifest_warnings(manifest),
        "active_job_id": meta.get("active_job_id"),
        "last_error": meta.get("last_error"),
        "source_label": (meta.get("source") or {}).get("dataset_label"),
        "needs_rerun": needs_rerun(meta),
    }


def workspace_detail(meta: dict[str, Any]) -> dict[str, Any]:
    out = dict(meta)
    out["modules_summary"] = modules_summary(meta.get("manifest") or {})
    out["warnings"] = manifest_warnings(meta.get("manifest") or {})
    out["needs_rerun"] = needs_rerun(meta)
    out["readonly"] = bool(meta.get("readonly", meta.get("kind") == "demo"))
    return out


def load_workspace(ws_id: str) -> dict[str, Any]:
    if ws_id == DEMO_ID:
        return demo_workspace()
    if not is_valid_workspace_id(ws_id):
        raise WorkspaceNotFound(f"Workspace '{ws_id}' was not found.")
    # Hosted mode: pull the authoritative copy from Supabase Storage when it changed
    # (e.g. the GitHub Actions worker published a new version). No-op in local mode.
    try:
        from . import hosted
    except ImportError:  # pragma: no cover - top-level module execution
        import hosted
    hosted.ensure_workspace_local(ws_id)
    path = workspace_meta_path(ws_id)
    if not wait_for_file(path):
        raise WorkspaceNotFound(f"Workspace '{ws_id}' was not found.")
    try:
        meta = read_json(path)
    except Exception:  # noqa: BLE001
        raise WorkspaceNotFound(f"Workspace '{ws_id}' could not be read.") from None
    meta.setdefault("id", ws_id)
    meta.setdefault("state", "draft")
    return meta


def save_workspace(meta: dict[str, Any], touch: bool = True) -> None:
    if meta.get("id") == DEMO_ID:
        raise WorkspaceReadonly("The built-in demo workspace is read-only.")
    if touch:
        meta["updated_at"] = now_iso()
    atomic_write_json(workspace_meta_path(meta["id"]), meta)


def list_workspaces() -> list[dict[str, Any]]:
    items = [workspace_summary(demo_workspace())]
    others: list[dict[str, Any]] = []
    try:
        from . import hosted
    except ImportError:  # pragma: no cover - top-level module execution
        import hosted
    ids: set[str] = set()
    if WORKSPACES_ROOT.exists():
        for p in sorted(WORKSPACES_ROOT.iterdir()):
            if p.is_dir() and p.name != "staging" and WORKSPACE_ID_RE.match(p.name):
                ids.add(p.name)
    ids.update(hosted.list_remote_workspace_ids())
    for ws_id in sorted(ids):
        try:
            others.append(workspace_summary(load_workspace(ws_id)))
        except WorkspaceNotFound:
            continue
    others.sort(key=lambda w: (w.get("created_at") or "", w["id"]), reverse=True)
    return items + others


def create_workspace_record(
    *,
    name: str,
    kind: str,
    source: dict[str, Any],
    config: dict[str, Any],
    mapping: dict[str, Any] | None,
    mapping_summary: list[dict[str, Any]] | None,
    manifest: dict[str, Any],
    windows: dict[str, Any] | None,
    categories: list[str] | None,
    counts: dict[str, Any] | None,
    quality: dict[str, Any] | None,
    normalize_report: dict[str, Any] | None,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    ws_id = workspace_id or new_workspace_id()
    now = now_iso()
    meta: dict[str, Any] = {
        "id": ws_id,
        "name": name,
        "kind": kind,
        "readonly": False,
        "state": "queued",
        "created_at": now,
        "updated_at": now,
        "active_version": None,
        "latest_version": None,
        "active_job_id": None,
        "last_job_id": None,
        "last_error": None,
        "source": source,
        "config": config,
        "trained_config": None,
        "mapping": mapping,
        "mapping_summary": mapping_summary,
        "manifest": manifest,
        "windows": windows,
        "categories": categories,
        "counts": counts,
        "quality": quality,
        "normalize_report": normalize_report,
    }
    (workspace_dir(ws_id) / "source").mkdir(parents=True, exist_ok=True)
    jobs_dir(ws_id).mkdir(parents=True, exist_ok=True)
    save_workspace(meta, touch=False)
    return meta


def delete_workspace_files(ws_id: str) -> None:
    if ws_id == DEMO_ID:
        raise WorkspaceReadonly("The built-in demo workspace cannot be deleted.")
    path = workspace_dir(ws_id)
    if path.exists():
        last_exc: Exception | None = None
        # On Windows a runner that has just written its terminal job record can still
        # hold its log file open for a few milliseconds; retry briefly instead of failing
        # the delete request with a 500.
        for _ in range(30):
            try:
                shutil.rmtree(path)
                last_exc = None
                break
            except FileNotFoundError:
                last_exc = None
                break
            except PermissionError as exc:
                last_exc = exc
                time.sleep(0.1)
        if last_exc is not None:
            raise last_exc
    invalidate_cache(ws_id)


# ---------------------------------------------------------------------------
# Version resolution + cache
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class WorkspaceVersion:
    workspace_id: str
    version: str
    processed: Path
    artifacts: Path
    meta: dict[str, Any]
    manifest: dict[str, Any]


def resolve_version(ws_id: str) -> WorkspaceVersion:
    """Return the active version paths for analytics, or raise NotReady/NotFound."""
    meta = load_workspace(ws_id)
    if ws_id == DEMO_ID:
        return WorkspaceVersion(DEMO_ID, "demo", DEMO_PROCESSED, DEMO_ARTIFACTS, meta, demo_manifest())
    version = meta.get("active_version")
    state = meta.get("state")
    if not version or state not in ("ready", "ready_with_warnings", "queued", "running"):
        reason = meta.get("last_error") or "The analysis has not finished yet."
        if state in ("queued", "running"):
            reason = "The analysis is still running. This workspace will be available when it finishes."
        elif state == "draft":
            reason = "This workspace is a draft and has not been analysed yet."
        raise WorkspaceNotReady(
            f"Workspace '{meta.get('name')}' is not ready yet.",
            workspace=ws_id, state=state, reason=reason,
        )
    processed, artifacts = version_dirs(ws_id, version)
    if not (artifacts.exists() and processed.exists()):
        raise WorkspaceNotReady(
            f"Workspace '{meta.get('name')}' files are missing.",
            workspace=ws_id, state=state, reason="The active analysis files are missing; run the analysis again.",
        )
    manifest = meta.get("manifest") or {}
    return WorkspaceVersion(ws_id, version, processed, artifacts, meta, manifest)


def require_module(ws_id: str, module: str) -> WorkspaceVersion:
    ctx = resolve_version(ws_id)
    entry = (ctx.manifest.get(module) or {})
    if not entry.get("available", False):
        reason = entry.get("reason") or f"{MODULE_LABELS.get(module, module)} is not available for this dataset."
        raise ModuleUnavailable(reason, module=module, reason=reason, workspace=ws_id)
    return ctx


_CACHE: "OrderedDict[tuple[Any, ...], Any]" = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 32


def cache_get_or_load(key: tuple[Any, ...], loader: Callable[[], Any]) -> Any:
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    value = loader()
    with _CACHE_LOCK:
        _CACHE[key] = value
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return value


def invalidate_cache(ws_id: str | None = None) -> None:
    with _CACHE_LOCK:
        if ws_id is None:
            _CACHE.clear()
        else:
            for k in [k for k in _CACHE if k and k[0] == ws_id]:
                _CACHE.pop(k, None)


def ws_json(ctx: WorkspaceVersion, name: str) -> dict[str, Any]:
    def load() -> dict[str, Any]:
        return read_json(ctx.artifacts / name)
    return cache_get_or_load(("json", ctx.workspace_id, ctx.version, name), load)


def ws_json_optional(ctx: WorkspaceVersion, name: str) -> dict[str, Any] | None:
    try:
        return ws_json(ctx, name)
    except FileNotFoundError:
        return None


def ws_parquet(ctx: WorkspaceVersion, name: str, root: str = "processed") -> Any:
    import pandas as pd
    base = ctx.processed if root == "processed" else ctx.artifacts
    path = base / name

    def load() -> Any:
        return pd.read_parquet(path)
    return cache_get_or_load(("parquet", ctx.workspace_id, ctx.version, root, name), load)


def ws_parquet_optional(ctx: WorkspaceVersion, name: str, root: str = "processed") -> Any | None:
    base = ctx.processed if root == "processed" else ctx.artifacts
    if not (base / name).exists():
        return None
    return ws_parquet(ctx, name, root)


def ws_processed_json(ctx: WorkspaceVersion, name: str) -> dict[str, Any]:
    """JSON written by pipeline step 1 (lives in ``processed/``, not ``artifacts/``)."""
    def load() -> dict[str, Any]:
        return read_json(ctx.processed / name)
    return cache_get_or_load(("pjson", ctx.workspace_id, ctx.version, name), load)


def ws_processed_json_optional(ctx: WorkspaceVersion, name: str) -> dict[str, Any] | None:
    try:
        return ws_processed_json(ctx, name)
    except FileNotFoundError:
        return None


def clear_cache() -> None:
    invalidate_cache(None)
