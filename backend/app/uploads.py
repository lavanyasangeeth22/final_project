"""RetailPulse Phase 1 - upload intake, staging, mapping preview and workspace creation.

CSV / XLSX / XLS files are streamed into ``data/workspaces/staging/<upload_id>/``
with a 100 MB cap, introspected (columns, inferred types, sample rows, suggested
mapping) and never kept after the workspace has been created from them.  Only the
canonical order-line parquet (mapped fields) is persisted in the workspace.
"""
from __future__ import annotations

import importlib.util
import re
import secrets
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd

try:  # imported as app.uploads by the API
    from . import hosted
    from . import jobs
    from . import workspaces as ws
except ImportError:  # pragma: no cover - direct script/test execution
    import hosted
    import jobs
    import workspaces as ws

_PIPELINE_DIR = ws.ROOT / "backend" / "pipeline"
if str(_PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(_PIPELINE_DIR))
from common import PipelineConfig, PipelineError  # noqa: E402
from normalize import (  # noqa: E402
    ALLOWED_EXTENSIONS,
    CANONICAL_FIELDS,
    CANONICAL_KEYS,
    CURRENCIES,
    DATE_FORMATS,
    MAX_UPLOAD_BYTES,
    MappingError,
    UploadFormatError,
    introspect,
    normalize_frame,
    read_table,
    validate_mapping,
)


def _load_prepare_module():
    path = _PIPELINE_DIR / "01_prepare_data.py"
    spec = importlib.util.spec_from_file_location("rp_prepare_data_shared", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_prepare_mod = None


def _prepare():
    global _prepare_mod
    if _prepare_mod is None:
        _prepare_mod = _load_prepare_module()
    return _prepare_mod


class WorkspaceValidationError(ws.WorkspaceError):
    status_code = 400
    code = "validation_error"


def _errors(message: str, errors: dict[str, str], **extra: Any) -> WorkspaceValidationError:
    first = next(iter(errors.values()), message)
    return WorkspaceValidationError(first, errors=errors, **extra)


# ---------------------------------------------------------------------------
# Names / staging
# ---------------------------------------------------------------------------
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f<>\"'`\\]")


def clean_workspace_name(raw: Any, fallback: str = "My workspace", max_len: int = 60) -> str:
    s = _CTRL_RE.sub(" ", str(raw or ""))
    s = " ".join(s.split()).strip(" .-_")
    if not s:
        s = fallback
    return s[:max_len].rstrip(" .-") or fallback


def safe_filename(name: str) -> str:
    base = Path(str(name or "upload")).name
    base = _CTRL_RE.sub("", base)
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" ._") or "upload"
    return base[:120]


def new_upload_id() -> str:
    return "up_" + secrets.token_hex(6)


def _staging_meta_path(upload_id: str) -> Path:
    return ws.staging_dir(upload_id) / "meta.json"


def _purge_if_expired(upload_id: str) -> Path:
    sdir = ws.staging_dir(upload_id)
    hosted.ensure_staging_local(upload_id)
    if not sdir.is_dir():
        raise ws.WorkspaceNotFound("Upload not found or expired. Upload the file again.")
    meta_path = sdir / "meta.json"
    if not meta_path.is_file() or (time.time() - meta_path.stat().st_mtime) > 24 * 3600:
        hosted.delete_staging_objects(upload_id)
        shutil.rmtree(sdir, ignore_errors=True)
        raise ws.WorkspaceNotFound("Upload expired (staged uploads are kept for 24 hours). Upload the file again.")
    return sdir


def load_staging_meta(upload_id: str) -> dict[str, Any]:
    sdir = _purge_if_expired(upload_id)
    return ws.read_json(sdir / "meta.json")


def delete_staging(upload_id: str) -> None:
    try:
        sdir = ws.staging_dir(upload_id)
    except ws.WorkspaceError:
        return
    hosted.delete_staging_objects(upload_id)
    shutil.rmtree(sdir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Upload intake
# ---------------------------------------------------------------------------
async def save_upload(upload, workspace_name: str | None = None, owner_id: str | None = None) -> dict[str, Any]:
    """Stream an UploadFile into staging with size/extension checks and introspect it."""
    if upload is None or not getattr(upload, "filename", None):
        raise UploadFormatError("Choose a CSV, XLSX or XLS file to upload.")
    fname = safe_filename(upload.filename)
    ext = Path(fname).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadFormatError(
            "Only .csv, .xlsx and .xls files are supported. Export your order data to one of those formats and try again.",
            status_code=415,
        )
    upload_id = new_upload_id()
    sdir = ws.STAGING_ROOT / upload_id
    sdir.mkdir(parents=True, exist_ok=False)
    dest = sdir / f"original{ext}"
    total = 0
    try:
        with open(dest, "wb") as out:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise UploadFormatError(
                        f"File is larger than the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB upload limit. "
                        "Aggregate or split the export and try again.",
                        status_code=413,
                    )
                out.write(chunk)
        if total == 0:
            raise UploadFormatError("The file is empty. Choose a CSV, XLSX or XLS file with a header row and data.")
        df, file_meta = read_table(dest, ext)
        info = introspect(df, file_meta)
        meta = {
            "upload_id": upload_id,
            "owner_id": owner_id,
            "filename": fname,
            "ext": ext,
            "size_bytes": total,
            "workspace_name": clean_workspace_name(workspace_name, fallback=Path(fname).stem or "My workspace"),
            "name_was_provided": bool(str(workspace_name or "").strip()),
            "created_at": ws.now_iso(),
            "row_count": info["row_count"],
            "columns": info["columns"],
            "suggested_mapping": info["suggested_mapping"],
            "sample_rows": info["sample_rows"],
            "sheet_names": info["sheet_names"],
            "selected_sheet": info["selected_sheet"],
        }
        ws.atomic_write_json(sdir / "meta.json", meta)
        hosted.publish_staging(upload_id)
        return _public_introspection(meta, info)
    except Exception:
        shutil.rmtree(sdir, ignore_errors=True)
        raise
    finally:
        try:
            await upload.close()
        except Exception:  # noqa: BLE001
            pass


def _public_introspection(meta: dict[str, Any], info: dict[str, Any]) -> dict[str, Any]:
    return {
        "upload_id": meta["upload_id"],
        "filename": meta["filename"],
        "size_bytes": meta["size_bytes"],
        "workspace_name": meta["workspace_name"],
        "columns": info["columns"],
        "sample_rows": info["sample_rows"],
        "row_count": info["row_count"],
        "suggested_mapping": info["suggested_mapping"],
        "sheet_names": info["sheet_names"],
        "selected_sheet": info["selected_sheet"],
        "canonical_fields": CANONICAL_FIELDS,
        "date_formats": list(DATE_FORMATS.keys()),
        "currencies": [{"code": k, "symbol": v["symbol"], "name": v["name"]} for k, v in CURRENCIES.items()],
        "limits": {
            "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
            "max_rows": 2_000_000,
            "max_columns": 80,
            "extensions": sorted(ALLOWED_EXTENSIONS),
        },
    }


def _check_upload_owner(meta: dict[str, Any], owner_id: str | None) -> None:
    """Hide another user's staged upload in hosted modes (same 404 as a missing upload)."""
    if owner_id is not None and meta.get("owner_id") != owner_id:
        raise ws.WorkspaceNotFound("Upload not found or expired. Upload the file again.")


def get_upload(upload_id: str, sheet_name: str | None = None, owner_id: str | None = None) -> dict[str, Any]:
    """Re-introspect a staged upload (optionally a different sheet)."""
    sdir = _purge_if_expired(upload_id)
    meta = ws.read_json(sdir / "meta.json")
    _check_upload_owner(meta, owner_id)
    if sheet_name and sheet_name != meta.get("selected_sheet"):
        dest = sdir / f"original{meta['ext']}"
        if meta["ext"] not in (".xlsx", ".xls"):
            raise UploadFormatError("A sheet can only be chosen for Excel workbooks.")
        df, file_meta = read_table(dest, meta["ext"], sheet_name=sheet_name)
        info = introspect(df, file_meta)
        meta.update({
            "columns": info["columns"], "suggested_mapping": info["suggested_mapping"],
            "sample_rows": info["sample_rows"], "sheet_names": info["sheet_names"],
            "selected_sheet": info["selected_sheet"], "row_count": info["row_count"],
        })
        ws.atomic_write_json(sdir / "meta.json", meta)
        hosted.publish_staging(upload_id)
    else:
        info = _read_info_from_meta(meta)
    return _public_introspection(meta, info)


def _read_info_from_meta(meta: dict[str, Any]) -> dict[str, Any]:
    return {k: meta.get(k) for k in (
        "columns", "sample_rows", "row_count", "suggested_mapping", "sheet_names", "selected_sheet",
    )}


# ---------------------------------------------------------------------------
# Normalization + preview
# ---------------------------------------------------------------------------
def _read_staged_raw(
    upload_id: str, sheet_name: str | None = None, owner_id: str | None = None,
) -> tuple[pd.DataFrame, dict[str, Any], dict[str, Any]]:
    sdir = _purge_if_expired(upload_id)
    meta = ws.read_json(sdir / "meta.json")
    _check_upload_owner(meta, owner_id)
    dest = sdir / f"original{meta['ext']}"
    if not dest.is_file():
        raise ws.WorkspaceNotFound("Upload not found or expired. Upload the file again.")
    chosen = sheet_name or meta.get("selected_sheet")
    df, file_meta = read_table(dest, meta["ext"], sheet_name=chosen if meta["ext"] != ".csv" else None)
    meta["selected_sheet"] = file_meta.get("selected_sheet") or chosen
    return df, meta, file_meta


def _preview_cfg(meta: dict[str, Any], config: dict[str, Any], cleaned_mapping: dict[str, Any]) -> PipelineConfig:
    return PipelineConfig.from_meta({
        "id": "preview", "kind": "uploaded", "name": meta.get("workspace_name") or "Preview",
        "source": {"dataset_label": meta.get("workspace_name") or "Preview"},
        "config": config, "mapping": cleaned_mapping,
    })


def preview_upload(
    upload_id: str, mapping: Any, config_raw: Any = None, date_format: str = "auto", sheet_name: str | None = None,
    owner_id: str | None = None,
) -> dict[str, Any]:
    """Normalize + run the in-memory prepare pass to preview quality and module availability."""
    raw, meta, _ = _read_staged_raw(upload_id, sheet_name, owner_id=owner_id)
    columns = [str(c) for c in raw.columns]
    try:
        config = ws.normalize_config(config_raw or {}, base=ws.DEFAULT_CONFIG)
    except ws.ConfigValidationError as exc:
        raise _errors(exc.message, exc.extra.get("errors") or {"config": exc.message}) from None
    try:
        canonical, report = normalize_frame(raw, mapping, {"date_format": date_format or "auto"})
    except MappingError as exc:
        errs = dict(exc.errors or {"mapping": exc.message})
        raise _errors(exc.message, errs) from None
    del raw
    if canonical.empty:
        msg = "No valid sales rows remain after parsing. Check the mapped date, quantity and price columns."
        raise _errors(msg, {"rows": msg}, report=report)
    cleaned = report["mapped_fields"]
    cfg = _preview_cfg(meta, config, cleaned)
    try:
        info = _prepare().prepare_data(canonical, cfg, None, norm_report=report, preview_only=True)
    except PipelineError as exc:
        raise _errors(str(exc), {"rows": str(exc)}, report=report) from None
    return {
        "currency": config["currency"],
        "currency_symbol": config["currency_symbol"],
        "date_start": info.get("date_start"),
        "date_end": info.get("date_end"),
        "counts": info.get("counts"),
        "quality": info.get("quality"),
        "windows": info.get("windows"),
        "module_availability": info.get("module_availability"),
        "preview_rows": info.get("preview_rows") or [],
        "categories": info.get("categories") or [],
        "category_mode": info.get("category_mode"),
        "normalize_report": report,
        "config": config,
    }


def _create_workspace_from_canonical(
    *,
    name: str,
    kind: str,
    source: dict[str, Any],
    config: dict[str, Any],
    mapping: dict[str, Any] | None,
    mapping_summary: list[dict[str, Any]] | None,
    canonical: pd.DataFrame,
    normalize_report: dict[str, Any],
    extra_source: dict[str, Any] | None = None,
    enqueue: bool = True,
    on_created: Any | None = None,
    created_by: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Persist canonical order lines + normalized report, create the metadata and queue v1."""
    ws_id = ws.new_workspace_id()
    placeholder = {
        k: ws._module_entry(k in ("overview", "insights", "assistant"),
                            None if k in ("overview", "insights", "assistant") else "The analysis has not finished yet.")
        for k in ws.MODULE_LABELS
    }
    counts_initial = {
        "rows_raw": int(normalize_report.get("rows_raw", len(canonical))),
        "rows_clean": int(len(canonical)),
        "customers": int(canonical["customer_id"].dropna().nunique()) if "customer_id" in canonical.columns else 0,
    }
    meta = ws.create_workspace_record(
        name=name, kind=kind, source={**(extra_source or {}), **source}, config=config,
        mapping=mapping, mapping_summary=mapping_summary,
        manifest=placeholder, windows=None, categories=None, counts=counts_initial, quality=None,
        normalize_report=normalize_report if kind == "uploaded" else None, workspace_id=ws_id,
    )
    wdir = ws.workspace_dir(ws_id)
    canonical.to_parquet(wdir / "source" / "normalized.parquet", index=False)
    ws.atomic_write_json(wdir / "source" / "normalize_report.json", normalize_report)
    if on_created is not None:
        on_created(meta)
    version = ws.next_version_name(ws_id)
    job = jobs.create_job(ws_id, version, created_by=created_by)
    meta["active_job_id"] = job["id"]
    meta["last_job_id"] = job["id"]
    ws.save_workspace(meta, touch=False)
    hosted.publish_workspace(ws_id, ("meta", "source", "jobs"))
    if enqueue:
        jobs.enqueue_job(ws_id, job["id"])
        try:
            # Dispatch can fail fast in durable mode; return the authoritative final record.
            job = jobs.read_job(ws_id, job["id"])
        except Exception:  # noqa: BLE001
            pass
    return meta, job


def create_workspace_from_upload(
    *,
    upload_id: str,
    name: str | None,
    mapping: Any,
    config_raw: Any = None,
    date_format: str = "auto",
    sheet_name: str | None = None,
    owner_id: str | None = None,
    enqueue: bool = True,
    on_created: Any | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    sdir = _purge_if_expired(upload_id)
    meta_stage = ws.read_json(sdir / "meta.json")
    _check_upload_owner(meta_stage, owner_id)
    raw, stage_meta, file_meta = _read_staged_raw(upload_id, sheet_name, owner_id=owner_id)
    columns = [str(c) for c in raw.columns]

    errors: dict[str, str] = {}
    config: dict[str, Any] = {}
    try:
        config = ws.normalize_config(config_raw or {}, base=ws.DEFAULT_CONFIG)
    except ws.ConfigValidationError as exc:
        errors.update(exc.extra.get("errors") or {"config": exc.message})

    if name is not None and str(name).strip() != "":
        clean_name = clean_workspace_name(name)
    else:
        clean_name = clean_workspace_name(stage_meta.get("workspace_name"), fallback=Path(stage_meta.get("filename", "upload")).stem or "My workspace")
    raw_format = date_format or "auto"
    if raw_format not in DATE_FORMATS:
        errors["date_format"] = f"Unknown date format '{raw_format}'."

    canonical: pd.DataFrame | None = None
    report: dict[str, Any] = {}
    cleaned_mapping: dict[str, Any] = {}
    try:
        canonical, report = normalize_frame(raw, mapping, {"date_format": raw_format})
        cleaned_mapping = report["mapped_fields"]
    except MappingError as exc:
        errors.update(exc.errors or {"mapping": exc.message})
    del raw
    if errors:
        raise _errors(next(iter(errors.values())), errors)
    assert canonical is not None
    if canonical.empty:
        msg = "No valid sales rows remain after parsing. Check the mapped date, quantity and price columns."
        raise _errors(msg, {"rows": msg}, report=report)

    source = {
        "dataset_label": clean_name,
        "filename": stage_meta.get("filename"),
        "size_bytes": stage_meta.get("size_bytes"),
        "ext": stage_meta.get("ext"),
        "sheet": stage_meta.get("selected_sheet"),
        "date_format_used": report.get("date_format_used"),
        "price_source": report.get("price_source"),
        "customer_id_mode": report.get("customer_id_mode"),
        "rows_raw": report.get("rows_raw"),
    }
    mapping_summary = [
        {"field": f["key"], "label": f["label"], "column": cleaned_mapping.get(f["key"])}
        for f in CANONICAL_FIELDS
    ]
    ws_id_meta, job = _create_workspace_from_canonical(
        name=clean_name, kind="uploaded", source=source, config=config,
        mapping=cleaned_mapping, mapping_summary=mapping_summary,
        canonical=canonical, normalize_report=report, enqueue=enqueue,
        on_created=on_created, created_by=owner_id,
    )
    # The staged original (which may hold unmapped PII columns) is deleted after normalization.
    delete_staging(upload_id)
    return ws_id_meta, job
