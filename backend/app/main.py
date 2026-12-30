from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sys
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import pandas as pd
from fastapi import Body, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import auth as auth_mod
from . import db as db_mod
from . import exports as export_mod
from . import hosted as hosted_mod
from . import jobs as job_mod
from . import storage as storage_mod
from . import uploads as upload_mod
from . import workspaces as ws
from .assistant import AssistantError, assistant_status, chat as assistant_chat
from .uploads import UploadFormatError
from .simulator import run_pricing_simulation, run_targeting_simulation

ROOT = ws.ROOT
DIST = ROOT / "frontend" / "dist"
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

try:
    from samples import get_sample, list_samples, seed_sample
except Exception:  # pragma: no cover - samples are optional at import time
    get_sample = list_samples = seed_sample = None  # type: ignore[assignment]


@asynccontextmanager
async def lifespan(app: FastAPI):
    auth_mod.validate_auth_config()
    try:
        info = job_mod.startup_recovery()
        if info.get("failed_jobs") or info.get("staging_removed"):
            print(f"[startup] recovery: {info}", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[startup] recovery error: {type(exc).__name__}: {exc}", flush=True)
    yield


app = FastAPI(
    title="RetailPulse API",
    description=(
        "Retail analytics: demand forecasting, customer segmentation, churn/CLV scoring, "
        "pricing elasticity and targeting simulation, plus multi-workspace 'bring your own data' "
        "pipelines. Every analytics endpoint accepts an optional `workspace` query parameter "
        "(default `demo`, the read-only built-in workspace). In local mode workspaces are a data partition; "
        "with `RP_AUTH_MODE=supabase|required` every private workspace is guarded by Supabase session + org role. "
        "Unavailable modules return 409 with `{detail, module, reason, workspace}`; "
        "a workspace that is still running returns 409 with `{detail, state, reason, workspace}`."
    ),
    version="1.1.0",
    lifespan=lifespan,
)
def _allowed_origins() -> list[str]:
    return [o.strip().rstrip("/") for o in (os.environ.get("RP_ALLOWED_ORIGINS") or "").split(",") if o.strip()]


# Local dev keeps the permissive Phase 1 CORS behaviour. Hosted modes only allow the
# explicit origin allow-list (empty = same-origin only, which is the Vercel default).
_ORIGINS = _allowed_origins() if auth_mod.auth_enabled() else ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_ORIGINS,
    allow_credentials=bool(_ORIGINS) and _ORIGINS != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Error handling (workspace errors keep FastAPI's `detail` key + structured extras)
# ---------------------------------------------------------------------------
@app.exception_handler(ws.WorkspaceError)
async def _workspace_error_handler(request: Request, exc: ws.WorkspaceError) -> JSONResponse:
    body: dict[str, Any] = {"detail": exc.message}
    for k, v in (exc.extra or {}).items():
        if v is not None:
            body[k] = v
    return JSONResponse(status_code=exc.status_code, content=body)


@app.exception_handler(UploadFormatError)
async def _upload_error_handler(request: Request, exc: UploadFormatError) -> JSONResponse:
    return JSONResponse(status_code=int(getattr(exc, "status_code", 400) or 400), content={"detail": exc.message})


@app.exception_handler(db_mod.DatabaseError)
async def _database_error_handler(request: Request, exc: db_mod.DatabaseError) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={"detail": "The hosted database is temporarily unavailable. Please try again shortly."},
    )


@app.exception_handler(storage_mod.StorageError)
async def _storage_error_handler(request: Request, exc: storage_mod.StorageError) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={"detail": "The hosted file store is temporarily unavailable. Please try again shortly."},
    )


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def _scores(ctx: ws.WorkspaceVersion) -> pd.DataFrame:
    return ws.ws_parquet(ctx, "customer_scores.parquet", root="artifacts")


def _avail(ctx: ws.WorkspaceVersion | dict[str, Any], key: str) -> bool:
    manifest = ctx.manifest if isinstance(ctx, ws.WorkspaceVersion) else (ctx.get("manifest") or {})
    return bool((manifest.get(key) or {}).get("available", False))


def _cfg(ctx: ws.WorkspaceVersion) -> dict[str, Any]:
    return (ctx.meta or {}).get("config") or {}


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
_HEALTH_FILES = ["forecast.json", "segments.json", "churn_clv.json", "elasticity.json", "customer_scores.parquet"]


@app.get("/api/healthz")
def healthz() -> dict[str, Any]:
    """Liveness probe: the process is up (never touches external services)."""
    return {"status": "ok", "mode": auth_mod.auth_mode()}


@app.get("/api/readyz")
def readyz() -> JSONResponse:
    """Readiness probe: auth config, database, storage and hosted job dispatch are usable."""
    checks: dict[str, Any] = {}
    ok = True
    try:
        auth_info = auth_mod.validate_auth_config()
        checks["auth"] = {"ok": True, "mode": auth_info.get("mode")}
    except RuntimeError:
        checks["auth"] = {"ok": False, "mode": auth_mod.auth_mode()}
        ok = False

    job_mode = job_mod.jobs_mode()
    jobs_check: dict[str, Any] = {"ok": True, "mode": job_mode}
    if job_mod.durable_jobs_enabled():
        dispatch_ok = job_mod.github_dispatch_configured()
        jobs_check["dispatch_configured"] = dispatch_ok
        if not dispatch_ok:
            jobs_check["ok"] = False
        try:
            db_mod.check_db_ready()
            jobs_check["database"] = True
        except Exception:  # noqa: BLE001
            jobs_check["database"] = False
            jobs_check["ok"] = False
    checks["jobs"] = jobs_check
    if not jobs_check["ok"]:
        ok = False

    needs_db = job_mod.durable_jobs_enabled() or auth_mod.auth_enabled()
    if needs_db and not job_mod.durable_jobs_enabled():
        try:
            db_mod.check_db_ready()
            checks["database"] = {"ok": True}
        except Exception:  # noqa: BLE001
            checks["database"] = {"ok": False}
            ok = False
    elif needs_db and job_mod.durable_jobs_enabled():
        checks["database"] = {"ok": bool(jobs_check.get("database"))}

    storage_info = hosted_mod.storage_ready()
    checks["storage"] = {
        "ok": storage_info.get("ok") == "true",
        "mode": storage_info.get("mode"),
    }
    if checks["storage"]["ok"] is False:
        ok = False

    return JSONResponse(status_code=200 if ok else 503, content={"status": "ok" if ok else "unavailable", "checks": checks})


@app.get("/api/health")
def health(workspace: str = Query(default=ws.DEMO_ID, description="Workspace id (default demo)")) -> dict[str, Any]:
    if workspace == ws.DEMO_ID:
        ctx = ws.resolve_version(ws.DEMO_ID)
        arts = {name: (ctx.artifacts / name).exists() for name in _HEALTH_FILES}
        rows = {"scored_customers": int(len(_scores(ctx))) if arts["customer_scores.parquet"] else 0}
        # Keep the original demo response shape; workspace fields are additive.
        return {
            "status": "ok", "artifacts": arts, "rows": rows,
            "workspace": ws.DEMO_ID, "state": "ready", "active_version": "demo", "modules": ws.modules_summary(ctx.manifest),
        }
    meta = ws.load_workspace(workspace)
    state = meta.get("state") or "draft"
    active = meta.get("active_version")
    arts = {name: False for name in _HEALTH_FILES}
    rows = {"scored_customers": 0}
    if active and state in ("ready", "ready_with_warnings", "queued", "running"):
        try:
            ctx = ws.resolve_version(workspace)
            arts = {name: (ctx.artifacts / name).exists() for name in _HEALTH_FILES}
            if arts["customer_scores.parquet"]:
                rows = {"scored_customers": int(len(_scores(ctx)))}
        except ws.WorkspaceError:
            pass
    return {
        "status": "ok" if state in ("ready", "ready_with_warnings") else state,
        "artifacts": arts, "rows": rows, "workspace": workspace, "state": state,
        "active_version": active, "modules": ws.modules_summary(meta.get("manifest")),
        "reason": meta.get("last_error"),
    }


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------
@app.get("/api/overview")
def overview(workspace: str = Query(default=ws.DEMO_ID)) -> dict[str, Any]:
    ctx = ws.require_module(workspace, "overview")
    eda = ws.ws_processed_json(ctx, "eda_summary.json")
    return {
        "generated_at": eda.get("generated_at"),
        "kpis": eda["kpis"],
        "monthly": eda["monthly"],
        "weekly_revenue": eda["weekly_revenue"],
        "revenue_by_category": eda["revenue_by_category"],
        "revenue_by_country": eda["revenue_by_country"],
        "top_products": eda["top_products"],
        "revenue_by_weekday": eda["revenue_by_weekday"],
        "revenue_by_hour": eda["revenue_by_hour"],
        "quality": eda["quality"],
        "workspace": ctx.workspace_id,
        "version": ctx.version,
    }


# ---------------------------------------------------------------------------
# Forecast
# ---------------------------------------------------------------------------
def _scoped(payload: dict[str, Any], ctx: ws.WorkspaceVersion) -> dict[str, Any]:
    """Echo the workspace id + artifact version on raw artifact payloads (additive fields)."""
    return {**payload, "workspace": ctx.workspace_id, "version": ctx.version}


@app.get("/api/forecast")
def forecast(
    series: str | None = Query(default=None, description="Series name, e.g. 'Total' or a category"),
    workspace: str = Query(default=ws.DEMO_ID),
) -> dict[str, Any]:
    ctx = ws.require_module(workspace, "forecast")
    fc = ws.ws_json(ctx, "forecast.json")
    if series is not None:
        key = _resolve_series(fc["categories"], series)
        return _scoped({
            "generated_at": fc["generated_at"],
            "target": fc["target"],
            "method": fc["method"],
            "n_weeks_history": fc["n_weeks_history"],
            "holdout": fc["holdout"],
            "future_horizon_weeks": fc["future_horizon_weeks"],
            "best_model": fc["best_model"],
            "comparison": fc["comparison"],
            "feature_importance": fc["feature_importance"],
            "categories": fc["categories"],
            "series_name": key,
            "series": {key: fc["series"][key]},
        }, ctx)
    return _scoped(fc, ctx)


def _resolve_series(categories: list[str], name: str) -> str:
    for c in categories:
        if c.lower() == name.lower():
            return c
    raise HTTPException(status_code=404, detail=f"Unknown series '{name}'. Available: {categories}")


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------
@app.get("/api/segments")
def segments(workspace: str = Query(default=ws.DEMO_ID)) -> dict[str, Any]:
    ctx = ws.require_module(workspace, "segments")
    return _scoped(ws.ws_json(ctx, "segments.json"), ctx)


# ---------------------------------------------------------------------------
# Churn & CLV
# ---------------------------------------------------------------------------
@app.get("/api/churn-clv")
def churn_clv(workspace: str = Query(default=ws.DEMO_ID)) -> dict[str, Any]:
    ctx = ws.require_module(workspace, "churn_clv")
    return _scoped(ws.ws_json(ctx, "churn_clv.json"), ctx)


# ---------------------------------------------------------------------------
# Customer explorer
# ---------------------------------------------------------------------------
SORT_COLS = export_mod.SORT_COLS
CUSTOMER_FIELDS = [
    "customer_id", "country", "segment", "risk_band", "recency_days", "frequency", "monetary",
    "total_units", "avg_order_value", "n_products", "tenure_days", "active_months", "is_uk",
    "r_score", "f_score", "m_score", "orders_last_90d", "spend_last_90d",
    "churn_prob", "clv_pred", "clv_to_monetary",
]


def _customer_record(row: pd.Series) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in CUSTOMER_FIELDS:
        if k not in row:
            continue
        v = row[k]
        if isinstance(v, (int,)) and not isinstance(v, bool):
            out[k] = int(v)
            continue
        try:
            import numpy as np
            if isinstance(v, (np.integer,)):
                out[k] = int(v)
                continue
            if isinstance(v, (np.floating, float)):
                out[k] = round(float(v), 4)
                continue
            if isinstance(v, (np.bool_, bool)):
                out[k] = bool(v)
                continue
        except Exception:  # noqa: BLE001
            pass
        if hasattr(v, "item"):
            try:
                v = v.item()
            except Exception:  # noqa: BLE001
                pass
        out[k] = v
    return out


@app.get("/api/customers/filters")
def customer_filters(workspace: str = Query(default=ws.DEMO_ID)) -> dict[str, Any]:
    ctx = ws.require_module(workspace, "churn_clv")
    s = _scores(ctx)
    countries = (
        s["country"].value_counts().rename_axis("country").reset_index(name="customers").to_dict(orient="records")
    )
    return {
        "segments": sorted(s["segment"].unique().tolist()),
        "risk_bands": ["Low", "Medium", "High", "Critical"],
        "countries": countries,
        "total": int(len(s)),
        "workspace": ctx.workspace_id,
        "version": ctx.version,
    }


@app.get("/api/customers")
def customers(
    segment: str | None = None,
    risk_band: str | None = None,
    country: str | None = None,
    min_churn: float | None = Query(default=None, ge=0, le=1),
    max_churn: float | None = Query(default=None, ge=0, le=1),
    min_clv: float | None = Query(default=None, ge=0),
    search: str | None = None,
    sort: str = Query(default="churn_prob"),
    order: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    workspace: str = Query(default=ws.DEMO_ID),
) -> dict[str, Any]:
    if sort not in SORT_COLS:
        raise HTTPException(status_code=400, detail=f"sort must be one of {list(SORT_COLS)}")
    ctx = ws.require_module(workspace, "churn_clv")
    s = _scores(ctx)
    s = export_mod.filter_customers(
        s, segment=segment, risk_band=risk_band, country=country, min_churn=min_churn,
        max_churn=max_churn, min_clv=min_clv, search=search, sort=sort, order=order,
    )
    total = int(len(s))
    s = s.iloc[offset: offset + limit]
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_customer_record(row) for _, row in s.iterrows()],
        "workspace": ctx.workspace_id,
        "version": ctx.version,
    }


@app.get("/api/customers/{customer_id}")
def customer_detail(customer_id: int, workspace: str = Query(default=ws.DEMO_ID)) -> dict[str, Any]:
    ctx = ws.require_module(workspace, "churn_clv")
    s = _scores(ctx)
    hit = s.loc[s["customer_id"] == customer_id]
    if hit.empty:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    rec = _customer_record(hit.iloc[0])
    seg = ws.ws_json_optional(ctx, "segments.json")
    seg_meta = next((x for x in (seg or {}).get("segments", []) if x["name"] == rec["segment"]), None)
    rec["segment_meta"] = seg_meta
    return rec


# ---------------------------------------------------------------------------
# Price elasticity (raw artifact)
# ---------------------------------------------------------------------------
@app.get("/api/elasticity")
def elasticity(workspace: str = Query(default=ws.DEMO_ID)) -> dict[str, Any]:
    ctx = ws.require_module(workspace, "elasticity")
    return _scoped(ws.ws_json(ctx, "elasticity.json"), ctx)


# ---------------------------------------------------------------------------
# Pricing simulator
# ---------------------------------------------------------------------------
class PricingRequest(BaseModel):
    discounts: dict[str, float] = Field(
        default_factory=dict,
        description="Price move per category: 0-50 = discount %, negative (-25..0) = price increase %. Categories not listed default to 0.",
    )
    margin_pct: float | None = Field(default=None, ge=1.0, le=95.0, description="Gross margin on base price (%). Defaults to the workspace's default margin (35 for demo).")
    horizon_weeks: float | None = Field(default=None, ge=1.0, le=52.0, description="Number of weeks to simulate. Defaults to the workspace's default simulator horizon (4 for demo).")


def _pricing_for(ctx: ws.WorkspaceVersion, req: PricingRequest) -> dict[str, Any]:
    el = ws.ws_json(ctx, "elasticity.json")
    cats = {r["category"] for r in el["by_category"]}
    unknown = set(req.discounts) - cats
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown categories: {sorted(unknown)}")
    cfg = _cfg(ctx)
    margin = req.margin_pct if req.margin_pct is not None else float(cfg.get("default_margin_pct", 35.0))
    weeks = req.horizon_weeks if req.horizon_weeks is not None else float(cfg.get("default_horizon_weeks", 4.0))
    out = run_pricing_simulation(el, req.discounts, margin, weeks)
    out["workspace"] = ctx.workspace_id
    out["currency"] = cfg.get("currency", "GBP")
    out["currency_symbol"] = cfg.get("currency_symbol", "£")
    return out


@app.post("/api/simulate/pricing")
def simulate_pricing(req: PricingRequest, workspace: str = Query(default=ws.DEMO_ID)) -> dict[str, Any]:
    ctx = ws.require_module(workspace, "elasticity")
    return _pricing_for(ctx, req)


# ---------------------------------------------------------------------------
# Targeting simulator
# ---------------------------------------------------------------------------
class TargetingRequest(BaseModel):
    segments: list[str] = Field(default_factory=list, description="Segment names to include. Empty = all.")
    risk_bands: list[str] = Field(default_factory=list, description="Risk bands to include. Empty = all.")
    min_churn: float = Field(default=0.5, ge=0.0, le=1.0, description="Minimum predicted churn probability.")
    max_customers: int | None = Field(default=None, ge=1, le=20000, description="Cap targeted customers (ranked by CLV).")
    retention_lift_pct: float = Field(default=15.0, ge=0.0, le=100.0, description="Share of at-risk CLV recovered by the campaign among targeted customers (%).")
    offer_discount_pct: float = Field(default=10.0, ge=0.0, le=80.0)
    contact_cost: float = Field(default=0.75, ge=0.0, le=100.0, description="Cost to contact one customer, in the workspace currency.")
    margin_pct: float | None = Field(default=None, ge=1.0, le=95.0, description="Gross margin (%). Defaults to the workspace's default margin.")


def _targeting_for(ctx: ws.WorkspaceVersion, req: TargetingRequest) -> dict[str, Any]:
    seg = ws.ws_json_optional(ctx, "segments.json") or {}
    seg_meta = {x["name"]: x for x in seg.get("segments", [])}
    scores = _scores(ctx)
    all_segments = sorted(scores["segment"].unique().tolist())
    bad_seg = set(req.segments) - set(all_segments)
    if bad_seg:
        raise HTTPException(status_code=400, detail=f"Unknown segments: {sorted(bad_seg)}")
    bad_band = set(req.risk_bands) - {"Low", "Medium", "High", "Critical"}
    if bad_band:
        raise HTTPException(status_code=400, detail=f"Unknown risk bands: {sorted(bad_band)}")
    cfg = _cfg(ctx)
    payload = req.model_dump()
    if payload.get("margin_pct") is None:
        payload["margin_pct"] = float(cfg.get("default_margin_pct", 35.0))
    out = run_targeting_simulation(scores, seg_meta, payload)
    out["workspace"] = ctx.workspace_id
    out["currency"] = cfg.get("currency", "GBP")
    out["currency_symbol"] = cfg.get("currency_symbol", "£")
    return out


@app.post("/api/simulate/targeting")
def simulate_targeting(req: TargetingRequest, workspace: str = Query(default=ws.DEMO_ID)) -> dict[str, Any]:
    ctx = ws.require_module(workspace, "churn_clv")
    if not _avail(ctx, "segments"):
        raise ws.ModuleUnavailable(
            (ctx.manifest.get("segments") or {}).get("reason") or "Campaign Targeting needs customer segments.",
            module="segments", reason=(ctx.manifest.get("segments") or {}).get("reason"), workspace=ctx.workspace_id,
        )
    return _targeting_for(ctx, req)


# ---------------------------------------------------------------------------
# Model insights (aggregated, module-aware)
# ---------------------------------------------------------------------------
@app.get("/api/insights")
def insights(workspace: str = Query(default=ws.DEMO_ID)) -> dict[str, Any]:
    ctx = ws.require_module(workspace, "overview")
    eda = ws.ws_processed_json_optional(ctx, "eda_summary.json") or {}
    fc = ws.ws_json_optional(ctx, "forecast.json") if _avail(ctx, "forecast") else None
    seg = ws.ws_json_optional(ctx, "segments.json") if _avail(ctx, "segments") else None
    cc = ws.ws_json_optional(ctx, "churn_clv.json") if _avail(ctx, "churn_clv") else None
    el = ws.ws_json_optional(ctx, "elasticity.json") if _avail(ctx, "elasticity") else None

    out: dict[str, Any] = {
        "generated_at": (fc or seg or cc or el or eda).get("generated_at"),
        "workspace": ctx.workspace_id,
        "version": ctx.version,
        "data": {"kpis": eda.get("kpis"), "quality": eda.get("quality")},
        "forecast": None,
        "segmentation": None,
        "churn": None,
        "clv": None,
        "elasticity": None,
        "unavailable": {
            key: {"module": key, "label": ws.MODULE_LABELS[key], "reason": (ctx.manifest.get(key) or {}).get("reason") or "Not available for this dataset.",
                  "warnings": (ctx.manifest.get(key) or {}).get("warnings") or []}
            for key in ws.CONDITIONAL_MODULES if not _avail(ctx, key)
        },
        "warnings": ws.manifest_warnings(ctx.manifest),
    }
    if fc:
        total_series = fc["series"]["Total"]
        out["forecast"] = {
            "best_model": fc["best_model"],
            "method": fc["method"],
            "target": fc["target"],
            "n_weeks_history": fc["n_weeks_history"],
            "holdout": fc["holdout"],
            "future_horizon_weeks": fc["future_horizon_weeks"],
            "comparison": fc["comparison"],
            "feature_importance": fc["feature_importance"],
            "total_metrics": total_series["metrics"],
            "per_series_metrics": {k: v["metrics"] for k, v in fc["series"].items()},
            "categories": fc["categories"],
        }
    if seg:
        out["segmentation"] = {
            "method": seg["method"],
            "k": seg["k"],
            "silhouette": seg["silhouette"],
            "silhouette_by_k": seg["silhouette_by_k"],
            "features": seg["features"],
            "total_customers": seg["total_customers"],
            "snapshot_date": seg["snapshot_date"],
            "segments": [
                {k: v for k, v in s.items() if k in ("name", "customers", "share_pct", "revenue", "revenue_share_pct", "avg_monetary", "avg_frequency", "avg_recency_days", "color")}
                for s in seg["segments"]
            ],
        }
    if cc:
        out["churn"] = {
            "best_model": cc["churn"]["best_model"],
            "comparison": cc["churn"]["comparison"],
            "feature_importance": cc["churn"]["feature_importance"],
            "risk_bands": cc["churn"]["risk_bands"],
            "calibration": cc["churn"]["calibration"],
            "modeling_setup": cc["modeling_setup"],
        }
        out["clv"] = {
            "best_model": cc["clv"]["best_model"],
            "method": cc["clv"].get("method"),
            "comparison": cc["clv"]["comparison"],
            "feature_importance": cc["clv"]["feature_importance"],
            "segment_clv": cc["clv"]["segment_clv"],
            "total_predicted_clv": cc["clv"]["total_predicted_clv"],
            "avg_predicted_clv": cc["clv"]["avg_predicted_clv"],
        }
    if el:
        out["elasticity"] = {
            "method": el["method"],
            "overall": el["overall"],
            "by_category": el["by_category"],
            "excluded_categories": el.get("excluded_categories") or [],
            "simulator_note": el["simulator_note"],
        }
    return out


# ---------------------------------------------------------------------------
# Workspace lifecycle API
# ---------------------------------------------------------------------------
_START_LOCK = threading.Lock()


def _detail(ws_id: str) -> dict[str, Any]:
    meta = ws.load_workspace(ws_id)
    out = ws.workspace_detail(meta)
    jobs = job_mod.list_jobs(ws_id, limit=10)
    active = job_mod.active_job(ws_id)
    out["latest_job"] = jobs[0] if jobs else None
    out["active_job"] = job_mod.public_job(active) if active else None
    if ws_id == ws.DEMO_ID:
        out["jobs"] = []
    else:
        out["jobs"] = jobs
    return out


def _start_job_locked(ws_id: str, created_by: str | None = None) -> dict[str, Any]:
    """Caller must hold ``_START_LOCK``. Validates, creates the queued job and persists state.

    Dispatching the job (in-process thread or GitHub workflow) happens OUTSIDE the lock
    in the route handler so a slow provider never blocks other requests.
    """
    meta = ws.load_workspace(ws_id)
    if ws_id == ws.DEMO_ID:
        raise ws.WorkspaceReadonly("The built-in demo workspace is read-only.")
    if job_mod.active_job(ws_id) is not None:
        raise ws.WorkspaceConflict(
            "An analysis is already running for this workspace. Wait for it to finish before starting another.",
            workspace=ws_id,
        )
    source = ws.workspace_dir(ws_id) / "source" / "normalized.parquet"
    if not source.is_file():
        raise upload_mod.WorkspaceValidationError(
            "This workspace has no stored order lines. Upload the file again to run the analysis.",
            errors={"workspace": "This workspace has no stored order lines."},
        )
    version = ws.next_version_name(ws_id)
    job = job_mod.create_job(ws_id, version, created_by=created_by)
    meta["active_job_id"] = job["id"]
    meta["last_job_id"] = job["id"]
    meta["last_job_version"] = version
    meta["state"] = "queued"
    meta["last_error"] = None
    ws.save_workspace(meta)
    ws.invalidate_cache(ws_id)
    hosted_mod.publish_workspace(ws_id, ("meta", "jobs"))
    job_mod.sync_workspace_state(meta)
    return job


class UploadPreviewRequest(BaseModel):
    mapping: dict[str, str | None] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
    date_format: str = "auto"
    sheet_name: str | None = None


class WorkspaceCreateRequest(BaseModel):
    upload_id: str
    name: str | None = Field(default=None, max_length=120)
    mapping: dict[str, str | None] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
    date_format: str = "auto"
    sheet_name: str | None = None


class WorkspacePatchRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    config: dict[str, Any] | None = None
    currency: str | None = None
    default_margin_pct: float | None = None
    forecast_horizon_weeks: int | None = None
    outcome_months: int | None = None
    default_horizon_weeks: float | None = None
    remove_exact_duplicates: bool | None = None
    return_prefix: str | None = None
    category_mode: str | None = None


class RunWorkspaceRequest(BaseModel):
    config: dict[str, Any] | None = None


def _audit_workspace(user: auth_mod.AuthUser | None, workspace_id: str, action: str, metadata: dict[str, Any] | None = None) -> None:
    """Best-effort audit helper: resolves the org via membership and never breaks the request."""
    if not auth_mod.auth_enabled() or user is None or user.is_local:
        return
    try:
        org_id, _ = auth_mod.db.get_workspace_org_role(workspace_id, user.id)
        if org_id:
            auth_mod.db.log_audit_event(org_id, user.id, action, "workspace", workspace_id, metadata or {})
    except auth_mod.db.DatabaseError:
        pass


_DOCS_PATHS = {"/docs", "/docs/", "/redoc", "/redoc/", "/openapi.json", "/docs/oauth2-redirect"}
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _request_origin_allowed(request: Request) -> bool:
    """Origin/Sec-Fetch-Site CSRF check for cookie-authenticated unsafe requests.

    Requests without browser metadata (server-to-server, curl, existing tests) are allowed;
    when a browser supplies ``Origin`` it must match this host or ``RP_ALLOWED_ORIGINS``.
    """
    origin = (request.headers.get("origin") or "").strip()
    if origin:
        if origin.lower() == "null":
            return False
        parsed = urlsplit(origin)
        if not parsed.scheme or not parsed.netloc:
            return False
        if origin.rstrip("/").lower() in {o.lower() for o in _allowed_origins()}:
            return True
        hosts = {
            (request.headers.get("host") or "").strip().lower(),
            (request.headers.get("x-forwarded-host") or "").strip().lower(),
        }
        hosts.discard("")
        return parsed.netloc.lower() in hosts
    if (request.headers.get("sec-fetch-site") or "").strip().lower() == "cross-site":
        return False
    return True


@app.middleware("http")
async def _workspace_auth_guard(request: Request, call_next):
    if auth_mod.auth_enabled() and request.method != "OPTIONS":
        path = request.url.path
        # Hosted modes do not expose interactive API docs publicly.
        if path in _DOCS_PATHS:
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        if path.startswith("/api/internal/"):
            # Worker callbacks authenticate with a shared secret, never a browser cookie.
            return await call_next(request)
        if request.method in _UNSAFE_METHODS and path.startswith("/api/") and not _request_origin_allowed(request):
            return JSONResponse(status_code=403, content={"detail": "Cross-origin request rejected."})
        if path.startswith("/api/") and not path.startswith("/api/auth/"):
            ws_param = request.query_params.get("workspace")
            if ws_param and ws_param != ws.DEMO_ID:
                try:
                    auth_mod.require_workspace_role(request, ws_param, "viewer")
                except HTTPException as exc:
                    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    return await call_next(request)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    connect = " ".join(["'self'", *_allowed_origins()])
    csp = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        f"connect-src {connect}; "
        "img-src 'self' data: blob:; "
        "font-src 'self' data:; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'"
    )
    response.headers.setdefault("Content-Security-Policy", csp)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.get("/api/workspaces")
def list_workspaces(request: Request) -> dict[str, Any]:
    items = ws.list_workspaces()
    if auth_mod.auth_enabled():
        user = auth_mod.optional_user(request)
        if user is None:
            return {"items": [w for w in items if w.get("id") == ws.DEMO_ID]}
        allowed: list[dict[str, Any]] = []
        for w in items:
            if w.get("id") == ws.DEMO_ID:
                allowed.append(w)
                continue
            try:
                _, role = auth_mod.db.get_workspace_org_role(str(w.get("id")), user.id)
                if role:
                    allowed.append({**w, "role": role})
            except auth_mod.db.DatabaseError:
                continue
        return {"items": allowed}
    return {"items": items}


def _upload_owner(user: auth_mod.AuthUser) -> str | None:
    """Owner scope for staged uploads (unscoped in local mode for backwards compatibility)."""
    return user.id if auth_mod.auth_enabled() and not user.is_local else None


def _register_workspace_in_db(user: auth_mod.AuthUser, meta: dict[str, Any]) -> None:
    """Attach a newly created workspace to the user's personal org (best effort, hosted modes)."""
    if not auth_mod.auth_enabled() or user.is_local:
        return
    try:
        org = auth_mod.db.ensure_personal_org(user.id, user.email)
        auth_mod.db.register_workspace(
            org_id=str(org["id"]),
            workspace_id=str(meta["id"]),
            name=str(meta.get("name") or "Workspace"),
            kind=str(meta.get("kind") or "uploaded"),
            created_by=user.id,
            state=str(meta.get("state") or "queued"),
            config_json=meta.get("config") or {},
            mapping_json=meta.get("mapping") or {},
            source_json=meta.get("source") or {},
        )
        auth_mod.db.log_audit_event(
            org.get("id"), user.id, "workspace.create", "workspace", meta["id"],
            {"name": meta.get("name"), "kind": meta.get("kind")},
        )
    except auth_mod.db.DatabaseError:
        pass


@app.post("/api/workspaces/uploads")
async def upload_dataset(
    request: Request,
    file: UploadFile = File(..., description="CSV, XLSX or XLS order export (max 100 MB, 2,000,000 rows, 80 columns)"),
    workspace_name: str | None = Form(default=None),
) -> dict[str, Any]:
    user = auth_mod.require_editor(request)
    return await upload_mod.save_upload(file, workspace_name, owner_id=_upload_owner(user))


@app.get("/api/workspaces/uploads/{upload_id}")
def get_upload(request: Request, upload_id: str, sheet_name: str | None = Query(default=None)) -> dict[str, Any]:
    user = auth_mod.require_editor(request)
    return upload_mod.get_upload(upload_id, sheet_name, owner_id=_upload_owner(user))


@app.post("/api/workspaces/uploads/{upload_id}/preview")
def preview_upload(request: Request, upload_id: str, req: UploadPreviewRequest) -> dict[str, Any]:
    user = auth_mod.require_editor(request)
    return upload_mod.preview_upload(
        upload_id, req.mapping, req.config, req.date_format, req.sheet_name, owner_id=_upload_owner(user),
    )


@app.post("/api/workspaces", status_code=201)
def create_workspace(request: Request, req: WorkspaceCreateRequest) -> dict[str, Any]:
    user = auth_mod.require_editor(request)
    meta, job = upload_mod.create_workspace_from_upload(
        upload_id=req.upload_id, name=req.name, mapping=req.mapping, config_raw=req.config,
        date_format=req.date_format, sheet_name=req.sheet_name, owner_id=_upload_owner(user),
        enqueue=False,
    )
    _register_workspace_in_db(user, meta)
    job_mod.enqueue_job(meta["id"], job["id"])
    try:
        job = job_mod.read_job(meta["id"], job["id"])
    except Exception:  # noqa: BLE001
        pass
    return {"workspace": _detail(meta["id"]), "job_id": job["id"], "job": job_mod.public_job(job)}


@app.get("/api/samples")
def samples_index() -> dict[str, Any]:
    if list_samples is None:
        return {"items": []}
    return {"items": list_samples()}


@app.get("/api/samples/{sample_id}")
def sample_detail(sample_id: str) -> dict[str, Any]:
    if get_sample is None or sample_id not in {s["id"] for s in list_samples()}:
        raise ws.WorkspaceNotFound(f"Sample '{sample_id}' was not found.")
    return get_sample(sample_id)


@app.post("/api/workspaces/samples/{sample_id}", status_code=201)
def create_sample_workspace(request: Request, sample_id: str) -> dict[str, Any]:
    user = auth_mod.require_editor(request)
    if seed_sample is None or sample_id not in {s["id"] for s in list_samples()}:
        raise ws.WorkspaceNotFound(f"Sample '{sample_id}' was not found.")
    meta, job = seed_sample(sample_id, enqueue=False)
    _register_workspace_in_db(user, meta)
    job_mod.enqueue_job(meta["id"], job["id"])
    try:
        job = job_mod.read_job(meta["id"], job["id"])
    except Exception:  # noqa: BLE001
        pass
    return {"workspace": _detail(meta["id"]), "job_id": job["id"], "job": job_mod.public_job(job)}


@app.get("/api/workspaces/{workspace_id}")
def get_workspace(request: Request, workspace_id: str) -> dict[str, Any]:
    auth_mod.require_workspace_role(request, workspace_id, "viewer")
    return _detail(workspace_id)


@app.patch("/api/workspaces/{workspace_id}")
def patch_workspace(request: Request, workspace_id: str, req: WorkspacePatchRequest) -> dict[str, Any]:
    user, _ = auth_mod.require_workspace_role(request, workspace_id, "editor")
    if workspace_id == ws.DEMO_ID:
        raise ws.WorkspaceReadonly("The built-in demo workspace is read-only.")
    with _START_LOCK:
        meta = ws.load_workspace(workspace_id)
        if job_mod.active_job(workspace_id) is not None:
            raise ws.WorkspaceConflict(
                "An analysis is running for this workspace. Wait for it to finish before changing settings.",
                workspace=workspace_id,
            )
        updates: dict[str, Any] = {}
        if req.config:
            updates.update(req.config)
        for k in (
            "currency", "default_margin_pct", "forecast_horizon_weeks", "outcome_months",
            "default_horizon_weeks", "remove_exact_duplicates", "return_prefix", "category_mode",
        ):
            v = getattr(req, k)
            if v is not None:
                updates[k] = v
        if updates:
            meta["config"] = ws.normalize_config(updates, base=meta.get("config") or dict(ws.DEFAULT_CONFIG))
        if req.name is not None:
            if not str(req.name).strip():
                raise upload_mod.WorkspaceValidationError(
                    "Workspace name cannot be blank.", errors={"name": "Workspace name cannot be blank."},
                )
            meta["name"] = upload_mod.clean_workspace_name(req.name)
        ws.save_workspace(meta)
        ws.invalidate_cache(workspace_id)
        hosted_mod.publish_workspace(workspace_id, ("meta",))
        job_mod.sync_workspace_state(meta)
    changed = sorted(set(updates.keys()) | ({"name"} if req.name is not None else set()))
    _audit_workspace(user, workspace_id, "workspace.update", {"fields": changed})
    return _detail(workspace_id)


@app.delete("/api/workspaces/{workspace_id}", status_code=204)
def delete_workspace(request: Request, workspace_id: str) -> Response:
    user, _ = auth_mod.require_workspace_role(request, workspace_id, "owner")
    if workspace_id == ws.DEMO_ID:
        raise ws.WorkspaceReadonly("The built-in demo workspace cannot be deleted.")
    with _START_LOCK:
        ws.load_workspace(workspace_id)  # 404 if unknown
        if job_mod.active_job(workspace_id) is not None:
            raise ws.WorkspaceConflict(
                "The analysis is still running for this workspace. Wait for it to finish before deleting it.",
                workspace=workspace_id,
            )
        hosted_mod.delete_workspace_objects(workspace_id)
        ws.delete_workspace_files(workspace_id)
    if auth_mod.auth_enabled() and user is not None and not user.is_local:
        try:
            org_id, _ = auth_mod.db.get_workspace_org_role(workspace_id, user.id)
            auth_mod.db.soft_delete_workspace(workspace_id)
            if org_id:
                auth_mod.db.log_audit_event(org_id, user.id, "workspace.delete", "workspace", workspace_id, {})
        except auth_mod.db.DatabaseError:
            pass
    return Response(status_code=204)


@app.post("/api/workspaces/{workspace_id}/run")
def run_workspace(request: Request, workspace_id: str, req: RunWorkspaceRequest | None = Body(default=None)) -> dict[str, Any]:
    user, _ = auth_mod.require_workspace_role(request, workspace_id, "editor")
    if workspace_id == ws.DEMO_ID:
        raise ws.WorkspaceReadonly("The built-in demo workspace is read-only.")
    created_by = None if (user is None or user.is_local) else user.id
    with _START_LOCK:
        meta = ws.load_workspace(workspace_id)
        if job_mod.active_job(workspace_id) is not None:
            raise ws.WorkspaceConflict(
                "An analysis is already running for this workspace. Wait for it to finish before starting another.",
                workspace=workspace_id,
            )
        if req is not None and req.config:
            meta["config"] = ws.normalize_config(req.config, base=meta.get("config") or dict(ws.DEFAULT_CONFIG))
            ws.save_workspace(meta)
        job = _start_job_locked(workspace_id, created_by=created_by)
    job_mod.enqueue_job(workspace_id, job["id"])
    try:
        job = job_mod.read_job(workspace_id, job["id"])
    except ws.WorkspaceError:
        pass
    _audit_workspace(user, workspace_id, "workspace.run", {"job_id": job["id"], "version": job.get("version")})
    return {"job_id": job["id"], "job": job_mod.public_job(job), "workspace": _detail(workspace_id)}


@app.get("/api/workspaces/{workspace_id}/jobs")
def workspace_jobs(request: Request, workspace_id: str, limit: int = Query(default=10, ge=1, le=50)) -> dict[str, Any]:
    auth_mod.require_workspace_role(request, workspace_id, "viewer")
    return {"items": job_mod.list_jobs(workspace_id, limit=limit)}


@app.get("/api/workspaces/{workspace_id}/jobs/{job_id}")
def workspace_job_detail(request: Request, workspace_id: str, job_id: str) -> dict[str, Any]:
    auth_mod.require_workspace_role(request, workspace_id, "viewer")
    ws.load_workspace(workspace_id)  # 404 if unknown
    return job_mod.public_job(job_mod.read_job(workspace_id, job_id))


@app.post("/api/workspaces/{workspace_id}/jobs/{job_id}/cancel")
def cancel_workspace_job(request: Request, workspace_id: str, job_id: str) -> dict[str, Any]:
    user, _ = auth_mod.require_workspace_role(request, workspace_id, "editor")
    if workspace_id == ws.DEMO_ID:
        raise ws.WorkspaceReadonly("The built-in demo workspace is read-only.")
    ws.load_workspace(workspace_id)  # 404 if unknown
    job = job_mod.cancel_job(workspace_id, job_id)
    _audit_workspace(user, workspace_id, "job.cancel", {"job_id": job_id})
    return {"job": job_mod.public_job(job), "workspace": _detail(workspace_id)}


@app.post("/api/workspaces/{workspace_id}/jobs/{job_id}/retry")
def retry_workspace_job(request: Request, workspace_id: str, job_id: str) -> dict[str, Any]:
    user, _ = auth_mod.require_workspace_role(request, workspace_id, "editor")
    if workspace_id == ws.DEMO_ID:
        raise ws.WorkspaceReadonly("The built-in demo workspace is read-only.")
    created_by = None if (user is None or user.is_local) else user.id
    with _START_LOCK:
        ws.load_workspace(workspace_id)  # 404 if unknown
        previous = job_mod.read_job(workspace_id, job_id)
        if previous.get("state") not in ("failed", "cancelled"):
            raise ws.WorkspaceConflict(
                "Only failed or cancelled analyses can be retried.",
                workspace=workspace_id, job_id=job_id,
            )
        new_job = _start_job_locked(workspace_id, created_by=created_by)
    job_mod.enqueue_job(workspace_id, new_job["id"])
    try:
        new_job = job_mod.read_job(workspace_id, new_job["id"])
    except ws.WorkspaceError:
        pass
    _audit_workspace(user, workspace_id, "job.retry", {"job_id": new_job["id"], "retry_of": job_id})
    return {
        "job_id": new_job["id"],
        "job": job_mod.public_job(new_job),
        "workspace": _detail(workspace_id),
    }


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------
def _csv_response(text: str, filename: str) -> Response:
    return Response(
        content=text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class ScenarioExportRequest(BaseModel):
    type: Literal["pricing", "targeting"] = "pricing"
    inputs: dict[str, Any] = Field(default_factory=dict)


def _scenario_csv(ctx: ws.WorkspaceVersion, kind: str, inputs: dict[str, Any]) -> str:
    name = str((ctx.meta or {}).get("name") or ctx.workspace_id)
    cfg = _cfg(ctx)
    currency = cfg.get("currency", "GBP")
    if kind == "pricing":
        try:
            req = PricingRequest.model_validate(inputs or {})
        except Exception as exc:  # noqa: BLE001
            raise export_mod.ExportError(f"Invalid pricing scenario inputs: {exc}", errors={"inputs": str(exc)}) from None
        res = _pricing_for(ctx, req)
        return export_mod.pricing_scenario_csv(name, res, currency)
    if kind == "targeting":
        try:
            req = TargetingRequest.model_validate(inputs or {})
        except Exception as exc:  # noqa: BLE001
            raise export_mod.ExportError(f"Invalid targeting scenario inputs: {exc}", errors={"inputs": str(exc)}) from None
        res = _targeting_for(ctx, req)
        return export_mod.targeting_scenario_csv(name, res, currency)
    raise export_mod.ExportError("Scenario type must be 'pricing' or 'targeting'.")


@app.post("/api/workspaces/{workspace_id}/exports/scenario")
def export_scenario_post(request: Request, workspace_id: str, req: ScenarioExportRequest) -> Response:
    auth_mod.require_workspace_role(request, workspace_id, "viewer")
    ctx = ws.require_module(workspace_id, "elasticity" if req.type == "pricing" else "churn_clv")
    if req.type == "targeting" and not _avail(ctx, "segments"):
        raise ws.ModuleUnavailable(
            (ctx.manifest.get("segments") or {}).get("reason") or "Campaign Targeting needs customer segments.",
            module="segments", reason=(ctx.manifest.get("segments") or {}).get("reason"), workspace=ctx.workspace_id,
        )
    text = _scenario_csv(ctx, req.type, req.inputs)
    slug = export_mod.slugify(str((ctx.meta or {}).get("name") or workspace_id))
    return _csv_response(text, f"{slug}-{req.type}-scenario.csv")


@app.get("/api/workspaces/{workspace_id}/exports/{filename}")
def export_workspace(
    request: Request,
    workspace_id: str,
    filename: str,
    series: str | None = Query(default=None, description="Forecast export: limit to one series"),
    segment: str | None = None,
    risk_band: str | None = None,
    country: str | None = None,
    min_churn: float | None = Query(default=None, ge=0, le=1),
    max_churn: float | None = Query(default=None, ge=0, le=1),
    min_clv: float | None = Query(default=None, ge=0),
    search: str | None = None,
    sort: str = Query(default="churn_prob"),
    order: Literal["asc", "desc"] = "desc",
    type: Literal["pricing", "targeting"] = Query(default="pricing", description="Scenario export: pricing or targeting"),
    inputs: str | None = Query(default=None, description="Scenario export: JSON-encoded request body"),
) -> Response:
    auth_mod.require_workspace_role(request, workspace_id, "viewer")
    kind = filename.lower()
    if kind.endswith(".csv"):
        kind = kind[:-4]
    if kind not in ("forecast", "segments", "customers", "targets", "scenario"):
        raise HTTPException(status_code=404, detail=f"Unknown export '{filename}'. Use forecast.csv, segments.csv, customers.csv, targets.csv or scenario.csv.")
    slug = export_mod.slugify(str((ws.load_workspace(workspace_id)).get("name") or workspace_id))
    if kind == "forecast":
        ctx = ws.require_module(workspace_id, "forecast")
        try:
            text = export_mod.forecast_csv(ws.ws_json(ctx, "forecast.json"), series)
        except ws.WorkspaceNotFound as exc:
            raise HTTPException(status_code=404, detail=exc.message) from None
        return _csv_response(text, f"{slug}-forecast.csv")
    if kind == "segments":
        ctx = ws.require_module(workspace_id, "segments")
        seg = ws.ws_json(ctx, "segments.json")
        scores = ws.ws_parquet_optional(ctx, "customer_scores.parquet", root="artifacts")
        if scores is None:
            scores = pd.DataFrame()
        return _csv_response(export_mod.segments_csv(seg, scores), f"{slug}-segments.csv")
    if kind in ("customers", "targets"):
        ctx = ws.require_module(workspace_id, "churn_clv")
        scores = _scores(ctx)
        try:
            text = export_mod.customers_csv(
                scores, only_targets=(kind == "targets"), segment=segment, risk_band=risk_band, country=country,
                min_churn=min_churn, max_churn=max_churn, min_clv=min_clv, search=search, sort=sort, order=order,
            )
        except export_mod.ExportError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from None
        return _csv_response(text, f"{slug}-{kind}.csv")
    # scenario (GET): defaults or JSON-encoded inputs in the `inputs` query parameter
    import json as _json
    parsed: dict[str, Any] = {}
    if inputs:
        try:
            parsed = _json.loads(inputs)
            if not isinstance(parsed, dict):
                raise ValueError("inputs must be a JSON object")
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=f"Query parameter 'inputs' must be a JSON object: {exc}") from None
    ctx = ws.require_module(workspace_id, "elasticity" if type == "pricing" else "churn_clv")
    if type == "targeting" and not _avail(ctx, "segments"):
        raise ws.ModuleUnavailable(
            (ctx.manifest.get("segments") or {}).get("reason") or "Campaign Targeting needs customer segments.",
            module="segments", reason=(ctx.manifest.get("segments") or {}).get("reason"), workspace=ctx.workspace_id,
        )
    text = _scenario_csv(ctx, type, parsed)
    return _csv_response(text, f"{slug}-{type}-scenario.csv")


@app.get("/api/workspaces/{workspace_id}/report.pdf")
def workspace_report(request: Request, workspace_id: str, download: bool = Query(default=True)) -> Response:
    auth_mod.require_workspace_role(request, workspace_id, "viewer")
    ctx = ws.resolve_version(workspace_id)
    meta = ctx.meta
    payload, media, ext = export_mod.report_bytes(ctx, meta)
    slug = export_mod.slugify(str(meta.get("name") or workspace_id))
    disp = "attachment" if download else "inline"
    return Response(
        content=payload, media_type=media,
        headers={"Content-Disposition": f'{disp}; filename="retailpulse-{slug}-summary.{ext}"', "X-Report-Format": ext},
    )


# ---------------------------------------------------------------------------
# Pulse AI assistant (grounded chat over the active workspace's artifacts)
# ---------------------------------------------------------------------------
class AssistantMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class AssistantChatRequest(BaseModel):
    messages: list[AssistantMessage] = Field(min_length=1, max_length=40)
    page: str | None = Field(default=None, max_length=200)
    workspace: str = Field(default="demo", max_length=64)


class AuthCredentialsRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=6, max_length=256)
    display_name: str | None = Field(default=None, max_length=120)


def _user_json(user: auth_mod.AuthUser) -> dict[str, Any]:
    return {"id": user.id, "email": user.email, "role": user.role, "is_local": user.is_local}


_REFRESH_COOKIE_MAX_AGE = 60 * 60 * 24 * 30


def _secure_cookies() -> bool:
    return auth_mod.auth_enabled() and (os.environ.get("RP_INSECURE_COOKIES") != "1")


def _set_auth_cookie(response: Response, token: str, max_age: int = 3600) -> None:
    response.set_cookie(
        key=auth_mod.AUTH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=_secure_cookies(),
        max_age=max_age,
        path="/",
    )


def _set_refresh_cookie(response: Response, token: str, max_age: int = _REFRESH_COOKIE_MAX_AGE) -> None:
    response.set_cookie(
        key=auth_mod.REFRESH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=_secure_cookies(),
        max_age=max_age,
        path="/",
    )


def _set_session_cookies(response: Response, data: dict[str, Any]) -> str:
    tok = str(data.get("access_token") or "")
    if tok:
        _set_auth_cookie(response, tok, int(data.get("expires_in") or 3600))
    refresh = str(data.get("refresh_token") or "")
    if refresh:
        _set_refresh_cookie(response, refresh)
    return tok


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(key=auth_mod.AUTH_COOKIE_NAME, path="/")
    response.delete_cookie(key=auth_mod.REFRESH_COOKIE_NAME, path="/")


@app.post("/api/auth/login")
def auth_login(req: AuthCredentialsRequest, response: Response) -> dict[str, Any]:
    if not auth_mod.auth_enabled():
        return {"mode": "local", "authenticated": True, "user": _user_json(auth_mod.LOCAL_USER)}
    data = auth_mod.supabase_auth_request(
        "POST", "token?grant_type=password", body={"email": req.email.strip(), "password": req.password},
    )
    tok = _set_session_cookies(response, data)
    user = data.get("user") or {}
    uid = str(user.get("id") or "")
    if uid:
        try:
            auth_mod.db.ensure_personal_org(uid, user.get("email"))
        except auth_mod.db.DatabaseError:
            pass
    return {
        "mode": auth_mod.auth_mode(),
        "authenticated": bool(tok),
        "user": {"id": uid, "email": user.get("email"), "role": str(user.get("role") or "authenticated"), "is_local": False},
    }


@app.post("/api/auth/signup")
def auth_signup(req: AuthCredentialsRequest, response: Response) -> dict[str, Any]:
    if not auth_mod.auth_enabled():
        return {"mode": "local", "authenticated": True, "user": _user_json(auth_mod.LOCAL_USER)}
    payload: dict[str, Any] = {"email": req.email.strip(), "password": req.password}
    if req.display_name:
        payload["data"] = {"display_name": req.display_name.strip()}
    data = auth_mod.supabase_auth_request("POST", "signup", body=payload)
    tok = _set_session_cookies(response, data)
    user = data.get("user") or data
    uid = str(user.get("id") or "")
    if uid and tok:
        try:
            auth_mod.db.ensure_personal_org(uid, user.get("email"))
        except auth_mod.db.DatabaseError:
            pass
    return {
        "mode": auth_mod.auth_mode(),
        "authenticated": bool(tok),
        "email_confirmation_required": not bool(tok),
        "user": {"id": uid, "email": user.get("email"), "role": str(user.get("role") or "authenticated"), "is_local": False} if uid else None,
    }


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> dict[str, Any]:
    tok = auth_mod._extract_bearer(request)
    if auth_mod.auth_enabled() and tok:
        try:
            auth_mod.supabase_auth_request("POST", "logout", bearer=tok)
        except HTTPException:
            pass
        auth_mod.clear_token_cache()
    _clear_session_cookies(response)
    return {"ok": True}


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class ResetPasswordRequest(BaseModel):
    password: str = Field(min_length=6, max_length=256)
    access_token: str | None = Field(default=None, max_length=4096)
    refresh_token: str | None = Field(default=None, max_length=4096)
    token_hash: str | None = Field(default=None, max_length=512)
    code: str | None = Field(default=None, max_length=512)
    type: str | None = Field(default=None, max_length=32)


_RESET_GENERIC_MESSAGE = "If an account exists for that email, a password reset link is on its way."


@app.post("/api/auth/forgot-password")
def auth_forgot_password(req: ForgotPasswordRequest) -> dict[str, Any]:
    email = req.email.strip()
    if "@" not in email:
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if auth_mod.auth_enabled():
        auth_mod.supabase_auth_request("POST", "recover", body={"email": email})
    return {"ok": True, "mode": auth_mod.auth_mode(), "message": _RESET_GENERIC_MESSAGE}


@app.post("/api/auth/resend-confirmation")
def auth_resend_confirmation(req: ForgotPasswordRequest) -> dict[str, Any]:
    email = req.email.strip()
    if "@" not in email:
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if auth_mod.auth_enabled():
        auth_mod.supabase_auth_request("POST", "resend", body={"type": "signup", "email": email})
    return {
        "ok": True,
        "mode": auth_mod.auth_mode(),
        "message": "If that address is awaiting confirmation, a new confirmation email is on its way.",
    }


def _reset_session_from_recovery(req: ResetPasswordRequest) -> dict[str, Any]:
    """Turn the recovery material Supabase sends (session, code, token_hash) into a session."""
    access = (req.access_token or "").strip()
    if access:
        verified = auth_mod.verify_supabase_token(access)
        return {
            "access_token": access,
            "refresh_token": (req.refresh_token or "").strip() or None,
            "user": {"id": verified.id, "email": verified.email, "role": verified.role},
        }
    code = (req.code or "").strip()
    if code:
        data = auth_mod.supabase_auth_request(
            "POST", "token?grant_type=pkce", body={"auth_code": code},
        )
        if not data.get("access_token"):
            raise HTTPException(status_code=401, detail="This password reset link is invalid or has expired.")
        return data
    token_hash = (req.token_hash or "").strip()
    if token_hash:
        verify_type = (req.type or "recovery").strip() or "recovery"
        data = auth_mod.supabase_auth_request(
            "POST", "verify", body={"type": verify_type, "token_hash": token_hash},
        )
        if not data.get("access_token"):
            raise HTTPException(status_code=401, detail="This password reset link is invalid or has expired.")
        return data
    raise HTTPException(status_code=400, detail="A valid password reset link is required.")


@app.post("/api/auth/reset-password")
def auth_reset_password(req: ResetPasswordRequest, response: Response) -> dict[str, Any]:
    if not auth_mod.auth_enabled():
        return {"ok": True, "mode": "local", "authenticated": True, "user": _user_json(auth_mod.LOCAL_USER)}
    session = _reset_session_from_recovery(req)
    access = str(session.get("access_token") or "")
    if not access:
        raise HTTPException(status_code=401, detail="This password reset link is invalid or has expired.")
    updated = auth_mod.supabase_auth_request(
        "PUT", "user", body={"password": req.password}, bearer=access,
    )
    # Supabase rotates the session on password change; prefer the refreshed session when returned.
    new_access = str(updated.get("access_token") or access) if isinstance(updated, dict) else access
    new_refresh = str(updated.get("refresh_token") or session.get("refresh_token") or "")
    updated_user = None
    if isinstance(updated, dict):
        if isinstance(updated.get("user"), dict):
            updated_user = updated.get("user")
        elif updated.get("id"):
            updated_user = updated
    user = updated_user or session.get("user") or {}
    if not isinstance(user, dict):
        user = {}
    if updated.get("access_token"):
        _set_session_cookies(response, updated)
    else:
        _set_auth_cookie(response, new_access, 3600)
        if new_refresh:
            _set_refresh_cookie(response, new_refresh)
    auth_mod.clear_token_cache()
    uid = str(user.get("id") or "")
    return {
        "ok": True,
        "mode": auth_mod.auth_mode(),
        "authenticated": bool(new_access),
        "user": {"id": uid, "email": user.get("email"), "role": str(user.get("role") or "authenticated"), "is_local": False} if uid else None,
    }


@app.post("/api/auth/refresh")
def auth_refresh(request: Request) -> Response:
    if not auth_mod.auth_enabled():
        return JSONResponse(content={"ok": True, "mode": "local", "authenticated": True, "user": _user_json(auth_mod.LOCAL_USER)})
    refresh_tok = (request.cookies.get(auth_mod.REFRESH_COOKIE_NAME) or "").strip()
    if not refresh_tok:
        return JSONResponse(status_code=401, content={"detail": "No active session to refresh."})
    try:
        data = auth_mod.refresh_supabase_session(refresh_tok)
    except HTTPException as exc:
        if exc.status_code == 401:
            resp = JSONResponse(status_code=401, content={"detail": exc.detail})
            _clear_session_cookies(resp)
            return resp
        raise
    resp = JSONResponse(content={"ok": True, "mode": auth_mod.auth_mode(), "authenticated": True})
    _set_session_cookies(resp, data)
    auth_mod.clear_token_cache()
    return resp


@app.get("/api/orgs")
def list_orgs(request: Request) -> dict[str, Any]:
    user = auth_mod.require_user(request)
    if user.is_local or not auth_mod.auth_enabled():
        return {"items": [{"id": "local", "name": "Local Workspace", "slug": "local", "role": "owner"}]}
    try:
        return {"items": auth_mod.db.list_user_orgs(user.id)}
    except auth_mod.db.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None


# ---------------------------------------------------------------------------
# Organisation settings, members, invitations & ownership transfer
# ---------------------------------------------------------------------------
_INVITE_TTL_DAYS = 7
_ORG_ADMINS = ("owner", "admin")


class OrgCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class OrgPatchRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)


class MemberRoleRequest(BaseModel):
    # Ownership changes go through /transfer-ownership so an org never accumulates
    # accidental co-owners and the previous owner is demoted atomically.
    role: Literal["viewer", "editor", "admin"]


class InviteCreateRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: Literal["admin", "editor", "viewer"] = "editor"


class InviteAcceptRequest(BaseModel):
    token: str = Field(min_length=8, max_length=256)


class TransferOwnershipRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=64)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _hash_invite_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _parse_ts(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp (Postgres ``timestamptz`` or ``...Z``) into UTC."""
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _hosted_user(request: Request) -> auth_mod.AuthUser:
    user = auth_mod.require_user(request)
    if user.is_local or not auth_mod.auth_enabled():
        raise HTTPException(status_code=403, detail="Organisation management is only available in hosted deployments.")
    return user


def _org_access(org_id: str, user_id: str, min_role: str = "viewer") -> tuple[dict[str, Any], str]:
    """Return the caller's membership row + role, raising 404 (non-member) or 403 (too low)."""
    try:
        membership = db_mod.get_membership(org_id, user_id)
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    if not membership:
        raise HTTPException(status_code=404, detail="Organisation not found.")
    role = str(membership.get("role") or "")
    if auth_mod.ROLE_RANK.get(role, 0) < auth_mod.ROLE_RANK.get(min_role, 99):
        raise HTTPException(
            status_code=403,
            detail=f"This action requires the '{min_role}' role or higher in this organisation (you have '{role}').",
        )
    return membership, role


def _invite_email_matches(invite: dict[str, Any], user: auth_mod.AuthUser) -> bool:
    invited = str(invite.get("email") or "").strip().lower()
    actual = str(user.email or "").strip().lower()
    return bool(invited and actual and invited == actual)


def _invite_state_error(invite: dict[str, Any] | None) -> HTTPException | None:
    if not invite or invite.get("accepted_at"):
        return HTTPException(status_code=404, detail="Invitation not found or already used.")
    expires = _parse_ts(invite.get("expires_at"))
    if expires is None or expires <= _utc_now():
        return HTTPException(status_code=410, detail="This invitation has expired.")
    return None


@app.post("/api/orgs", status_code=201)
def create_org_endpoint(request: Request, req: OrgCreateRequest) -> dict[str, Any]:
    user = _hosted_user(request)
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Organisation name is required.")
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "org"
    slug = f"{base}-{secrets.token_hex(4)}"
    try:
        org = db_mod.create_org(name, slug, user.id)
        db_mod.log_audit_event(str(org["id"]), user.id, "org.create", "organisation", str(org["id"]), {"name": name})
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    return {"item": org}


@app.patch("/api/orgs/{org_id}")
def patch_org_endpoint(request: Request, org_id: str, req: OrgPatchRequest) -> dict[str, Any]:
    user = _hosted_user(request)
    _, role = _org_access(org_id, user.id, "admin")
    if req.name is None:
        raise HTTPException(status_code=422, detail="Nothing to update.")
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Organisation name is required.")
    try:
        org = db_mod.update_org(org_id, {"name": name})
        db_mod.log_audit_event(org_id, user.id, "org.update", "organisation", org_id, {"name": name})
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    return {"item": {**org, "role": role}}


@app.get("/api/orgs/{org_id}/members")
def list_org_members_endpoint(request: Request, org_id: str) -> dict[str, Any]:
    user = _hosted_user(request)
    _, role = _org_access(org_id, user.id, "viewer")
    try:
        org = db_mod.get_org(org_id) or {"id": org_id, "name": None, "slug": None}
        members = db_mod.list_org_members(org_id)
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    items = [{**m, "is_self": m.get("user_id") == user.id} for m in members]
    return {
        "items": items,
        "my_role": role,
        "org": {"id": org.get("id"), "name": org.get("name"), "slug": org.get("slug")},
    }


@app.patch("/api/orgs/{org_id}/members/{member_user_id}")
def patch_org_member_endpoint(
    request: Request, org_id: str, member_user_id: str, req: MemberRoleRequest,
) -> dict[str, Any]:
    user = _hosted_user(request)
    _, caller_role = _org_access(org_id, user.id, "admin")
    if member_user_id == user.id:
        raise HTTPException(
            status_code=400,
            detail="You cannot change your own role. Ask another owner to change it.",
        )
    new_role = req.role
    try:
        target = db_mod.get_membership(org_id, member_user_id)
        if not target:
            raise HTTPException(status_code=404, detail="Member not found.")
        target_role = str(target.get("role") or "")
        if caller_role == "admin" and target_role == "owner":
            raise HTTPException(status_code=403, detail="Only an owner can manage owner roles.")
        if target_role == new_role:
            return {
                "item": {
                    "org_id": org_id, "user_id": member_user_id, "role": new_role,
                    "email": db_mod.get_user_email(member_user_id),
                },
            }
        db_mod.update_membership_role(org_id, member_user_id, new_role)
        db_mod.log_audit_event(
            org_id, user.id, "member.role_update", "membership", member_user_id,
            {"from": target_role, "to": new_role},
        )
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    return {
        "item": {
            "org_id": org_id, "user_id": member_user_id, "role": new_role,
            "email": db_mod.get_user_email(member_user_id),
        },
    }


@app.delete("/api/orgs/{org_id}/members/{member_user_id}", status_code=204)
def delete_org_member_endpoint(request: Request, org_id: str, member_user_id: str) -> Response:
    user = _hosted_user(request)
    _, caller_role = _org_access(org_id, user.id, "admin")
    if member_user_id == user.id:
        raise HTTPException(
            status_code=400,
            detail="You cannot remove yourself from the organisation. Transfer ownership first or ask another owner.",
        )
    try:
        target = db_mod.get_membership(org_id, member_user_id)
        if not target:
            raise HTTPException(status_code=404, detail="Member not found.")
        target_role = str(target.get("role") or "")
        if caller_role == "admin" and target_role == "owner":
            raise HTTPException(status_code=403, detail="Only an owner can remove an owner.")
        db_mod.remove_membership(org_id, member_user_id)
        db_mod.log_audit_event(
            org_id, user.id, "member.remove", "membership", member_user_id, {"role": target_role},
        )
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    return Response(status_code=204)


@app.post("/api/orgs/{org_id}/transfer-ownership")
def transfer_ownership_endpoint(
    request: Request, org_id: str, req: TransferOwnershipRequest,
) -> dict[str, Any]:
    user = _hosted_user(request)
    _org_access(org_id, user.id, "owner")
    target_user_id = req.user_id.strip()
    if target_user_id == user.id:
        raise HTTPException(status_code=400, detail="You already own this organisation.")
    try:
        target = db_mod.get_membership(org_id, target_user_id)
        if not target:
            raise HTTPException(status_code=404, detail="Member not found.")
        if str(target.get("role") or "") == "owner":
            raise HTTPException(status_code=400, detail="This member is already an owner.")
        previous_role = db_mod.transfer_ownership(org_id, user.id, target_user_id)
        db_mod.log_audit_event(
            org_id, user.id, "ownership.transfer", "membership", target_user_id,
            {"from": user.id, "to": target_user_id, "previous_role": previous_role},
        )
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    return {"ok": True, "owner_id": target_user_id, "your_role": "admin"}


@app.get("/api/orgs/{org_id}/invites")
def list_org_invites_endpoint(request: Request, org_id: str) -> dict[str, Any]:
    user = _hosted_user(request)
    _org_access(org_id, user.id, "admin")
    try:
        rows = db_mod.list_pending_invitations(org_id)
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    now = _utc_now()
    items = []
    for r in rows:
        exp = _parse_ts(r.get("expires_at"))
        items.append({
            "id": r.get("id"), "org_id": r.get("org_id"), "email": r.get("email"),
            "role": r.get("role"), "expires_at": r.get("expires_at"),
            "created_at": r.get("created_at"),
            "expired": exp is None or exp <= now,
        })
    return {"items": items}


@app.post("/api/orgs/{org_id}/invites", status_code=201)
def create_org_invite_endpoint(request: Request, org_id: str, req: InviteCreateRequest) -> dict[str, Any]:
    user = _hosted_user(request)
    _org_access(org_id, user.id, "admin")
    email = req.email.strip().lower()
    if "@" not in email or email.startswith("@") or email.endswith("@") or " " in email:
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if user.email and email == user.email.strip().lower():
        raise HTTPException(status_code=400, detail="You cannot invite yourself.")
    role = req.role
    now = _utc_now()
    try:
        members = db_mod.list_org_members(org_id)
        if any(str(m.get("email") or "").strip().lower() == email for m in members):
            raise HTTPException(status_code=409, detail="That email already belongs to a member of this organisation.")
        for pending in db_mod.list_pending_invitations(org_id):
            pending_exp = _parse_ts(pending.get("expires_at"))
            if (
                str(pending.get("email") or "").strip().lower() == email
                and pending_exp is not None
                and pending_exp > now
            ):
                raise HTTPException(status_code=409, detail="An invitation is already pending for this email.")
        token = secrets.token_urlsafe(32)
        expires_at = _iso(now + timedelta(days=_INVITE_TTL_DAYS))
        invite = db_mod.create_invitation(org_id, email, role, _hash_invite_token(token), expires_at, user.id)
        db_mod.log_audit_event(
            org_id, user.id, "invite.create", "invitation", str(invite.get("id")),
            {"email": email, "role": role, "expires_at": expires_at},
        )
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    item = {
        "id": invite.get("id"), "org_id": invite.get("org_id"), "email": invite.get("email"),
        "role": invite.get("role"), "expires_at": invite.get("expires_at"),
        "created_at": invite.get("created_at"), "expired": False,
    }
    # No invitation email is sent: the inviter shares this single-use link with the invitee,
    # who opens it after signing in with the matching email address.
    return {"item": item, "token": token, "accept_path": f"/invite/{token}"}


@app.delete("/api/orgs/{org_id}/invites/{invite_id}", status_code=204)
def delete_org_invite_endpoint(request: Request, org_id: str, invite_id: str) -> Response:
    user = _hosted_user(request)
    _org_access(org_id, user.id, "admin")
    try:
        invite = db_mod.get_invitation(org_id, invite_id)
        if not invite:
            raise HTTPException(status_code=404, detail="Invitation not found.")
        db_mod.delete_invitation(org_id, invite_id)
        db_mod.log_audit_event(
            org_id, user.id, "invite.revoke", "invitation", invite_id,
            {"email": invite.get("email"), "role": invite.get("role")},
        )
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    return Response(status_code=204)


@app.get("/api/invites/{token}")
def preview_invite_endpoint(request: Request, token: str) -> dict[str, Any]:
    user = _hosted_user(request)
    try:
        invite = db_mod.get_invitation_by_token_hash(_hash_invite_token(token))
        err = _invite_state_error(invite)
        if err is not None:
            raise err
        if not _invite_email_matches(invite, user):
            raise HTTPException(status_code=403, detail="This invitation was sent to a different email address.")
        org_id = str(invite.get("org_id") or "")
        org = db_mod.get_org(org_id) or {}
        already_member = bool(db_mod.get_membership(org_id, user.id))
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    return {
        "org": {"id": org_id, "name": org.get("name"), "slug": org.get("slug")},
        "email": invite.get("email"),
        "role": invite.get("role"),
        "expires_at": invite.get("expires_at"),
        "already_member": already_member,
        "signed_in_as": user.email,
    }


@app.post("/api/invites/accept")
def accept_invite_endpoint(request: Request, req: InviteAcceptRequest) -> dict[str, Any]:
    user = _hosted_user(request)
    token = req.token.strip()
    try:
        invite = db_mod.get_invitation_by_token_hash(_hash_invite_token(token))
        err = _invite_state_error(invite)
        if err is not None:
            raise err
        if not _invite_email_matches(invite, user):
            raise HTTPException(status_code=403, detail="This invitation was sent to a different email address.")
        org_id = str(invite.get("org_id") or "")
        existing = db_mod.get_membership(org_id, user.id)
        already_member = existing is not None
        if existing:
            role = str(existing.get("role") or "")
        else:
            role = str(invite.get("role") or "viewer")
            db_mod.add_membership(org_id, user.id, role, invited_by=invite.get("created_by"))
        db_mod.mark_invitation_accepted(str(invite.get("id")))
        db_mod.log_audit_event(
            org_id, user.id, "invite.accept", "invitation", str(invite.get("id")),
            {"email": user.email, "role": role, "already_member": already_member},
        )
        org = db_mod.get_org(org_id) or {}
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="Organisation store is unavailable.") from None
    return {
        "ok": True,
        "org": {"id": org_id, "name": org.get("name"), "slug": org.get("slug")},
        "role": role,
        "already_member": already_member,
    }


@app.get("/api/auth/me")
def auth_me(request: Request, response: Response) -> dict[str, Any]:
    user = auth_mod.optional_user(request)
    if user is None and auth_mod.auth_enabled():
        # Page reload after the short-lived access cookie expired: silently refresh using
        # the HttpOnly refresh cookie so visitors are not bounced to the sign-in screen.
        refresh_tok = (request.cookies.get(auth_mod.REFRESH_COOKIE_NAME) or "").strip()
        if refresh_tok:
            try:
                data = auth_mod.refresh_supabase_session(refresh_tok)
                _set_session_cookies(response, data)
                auth_mod.clear_token_cache()
                u = data.get("user") or {}
                uid = str(u.get("id") or "")
                if uid:
                    user = auth_mod.AuthUser(id=uid, email=u.get("email"), role=str(u.get("role") or "authenticated"))
            except HTTPException as exc:
                if exc.status_code == 401:
                    _clear_session_cookies(response)
    return {
        "mode": auth_mod.auth_mode(),
        "authenticated": user is not None,
        "user": _user_json(user) if user is not None else None,
    }


@app.post("/api/internal/jobs/callback")
def internal_job_callback(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Authenticated worker -> API callback (shared secret, never a browser session)."""
    expected = (os.environ.get("RP_WORKER_SECRET") or "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="Worker callback is not configured.")
    supplied = (request.headers.get("X-RP-Worker-Token") or "").strip()
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=403, detail="Invalid worker token.")
    try:
        return job_mod.worker_callback(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except db_mod.DatabaseError:
        raise HTTPException(status_code=503, detail="The hosted database is temporarily unavailable.") from None


@app.get("/api/assistant/status")
def assistant_status_endpoint(
    request: Request,
    workspace: str | None = Query(default=None, description="Optional workspace id for module-aware messaging"),
) -> dict[str, Any]:
    out = assistant_status()
    if auth_mod.auth_enabled():
        # Public-hosting hardening: never expose local paths, provider or model name.
        out = {
            "configured": bool(out.get("configured")),
            "reason": out.get("reason"),
        }
    if workspace is not None:
        auth_mod.require_workspace_role(request, workspace, "viewer")
        meta = ws.load_workspace(workspace)
        out["workspace"] = {
            "id": meta["id"], "name": meta.get("name"), "state": meta.get("state"),
            "modules": ws.modules_summary(meta.get("manifest")),
        }
    return out


@app.post("/api/assistant/chat")
def assistant_chat_endpoint(request: Request, req: AssistantChatRequest) -> dict[str, Any]:
    auth_mod.require_workspace_role(request, req.workspace, "viewer")
    try:
        return assistant_chat([m.model_dump() for m in req.messages], req.page, workspace=req.workspace)
    except AssistantError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None


# ---------------------------------------------------------------------------
# Serve built frontend (production) when available
# ---------------------------------------------------------------------------
if DIST.exists():
    from fastapi.staticfiles import StaticFiles

    assets_dir = DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="Not found")
        candidate = DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        index = DIST / "index.html"
        if index.exists():
            return FileResponse(str(index))
        raise HTTPException(status_code=404, detail="Frontend not built")
