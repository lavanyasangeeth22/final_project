from __future__ import annotations

from functools import lru_cache
from typing import Any, Literal

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .simulator import run_pricing_simulation, run_targeting_simulation

from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "backend" / "artifacts"
PROC = ROOT / "data" / "processed"
DIST = ROOT / "frontend" / "dist"

app = FastAPI(
    title="RetailPulse API",
    description="Retail analytics: demand forecasting, customer segmentation, churn/CLV scoring and pricing/targeting simulation.",
    version="1.0.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@lru_cache(maxsize=None)
def load_json(path: str) -> dict[str, Any]:
    return json.loads((ART / path).read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def load_parquet(path: str) -> pd.DataFrame:
    return pd.read_parquet(PROC / path)


@lru_cache(maxsize=None)
def load_scores() -> pd.DataFrame:
    return pd.read_parquet(ART / "customer_scores.parquet")


@lru_cache(maxsize=None)
def load_eda() -> dict[str, Any]:
    return json.loads((PROC / "eda_summary.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict[str, Any]:
    required = ["forecast.json", "segments.json", "churn_clv.json", "elasticity.json", "customer_scores.parquet"]
    return {
        "status": "ok",
        "artifacts": {name: (ART / name).exists() for name in required},
        "rows": {"scored_customers": int(len(load_scores()))},
    }


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------
@app.get("/api/overview")
def overview() -> dict[str, Any]:
    eda = load_eda()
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
    }


# ---------------------------------------------------------------------------
# Forecast
# ---------------------------------------------------------------------------
@app.get("/api/forecast")
def forecast(series: str | None = Query(default=None, description="Series name, e.g. 'Total' or a category")) -> dict[str, Any]:
    fc = load_json("forecast.json")
    if series is not None:
        key = _resolve_series(fc["categories"], series)
        return {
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
        }
    return fc


def _resolve_series(categories: list[str], name: str) -> str:
    for c in categories:
        if c.lower() == name.lower():
            return c
    raise HTTPException(status_code=404, detail=f"Unknown series '{name}'. Available: {categories}")


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------
@app.get("/api/segments")
def segments() -> dict[str, Any]:
    return load_json("segments.json")


# ---------------------------------------------------------------------------
# Churn & CLV
# ---------------------------------------------------------------------------
@app.get("/api/churn-clv")
def churn_clv() -> dict[str, Any]:
    return load_json("churn_clv.json")


# ---------------------------------------------------------------------------
# Customer explorer
# ---------------------------------------------------------------------------
SORT_COLS = {
    "churn_prob": "churn_prob",
    "clv_pred": "clv_pred",
    "monetary": "monetary",
    "recency_days": "recency_days",
    "frequency": "frequency",
    "avg_order_value": "avg_order_value",
}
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
        if isinstance(v, (np.integer,)):
            out[k] = int(v)
        elif isinstance(v, (np.floating, float)):
            out[k] = round(float(v), 4)
        elif isinstance(v, (np.bool_, bool)):
            out[k] = bool(v)
        else:
            out[k] = v
    return out


@app.get("/api/customers/filters")
def customer_filters() -> dict[str, Any]:
    s = load_scores()
    countries = (
        s["country"].value_counts().rename_axis("country").reset_index(name="customers").to_dict(orient="records")
    )
    return {
        "segments": sorted(s["segment"].unique().tolist()),
        "risk_bands": ["Low", "Medium", "High", "Critical"],
        "countries": countries,
        "total": int(len(s)),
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
) -> dict[str, Any]:
    if sort not in SORT_COLS:
        raise HTTPException(status_code=400, detail=f"sort must be one of {list(SORT_COLS)}")
    s = load_scores()
    if segment:
        s = s.loc[s["segment"] == segment]
    if risk_band:
        s = s.loc[s["risk_band"] == risk_band]
    if country:
        s = s.loc[s["country"] == country]
    if min_churn is not None:
        s = s.loc[s["churn_prob"] >= min_churn]
    if max_churn is not None:
        s = s.loc[s["churn_prob"] <= max_churn]
    if min_clv is not None:
        s = s.loc[s["clv_pred"] >= min_clv]
    if search:
        q = search.strip().lstrip("#")
        mask = s["customer_id"].astype(str).str.contains(q, case=False, na=False) | s["country"].str.contains(q, case=False, na=False)
        s = s.loc[mask]
    total = int(len(s))
    s = s.sort_values(SORT_COLS[sort], ascending=(order == "asc")).iloc[offset: offset + limit]
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_customer_record(row) for _, row in s.iterrows()],
    }


@app.get("/api/customers/{customer_id}")
def customer_detail(customer_id: int) -> dict[str, Any]:
    s = load_scores()
    hit = s.loc[s["customer_id"] == customer_id]
    if hit.empty:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    rec = _customer_record(hit.iloc[0])
    seg_meta = next((x for x in load_json("segments.json")["segments"] if x["name"] == rec["segment"]), None)
    rec["segment_meta"] = seg_meta
    return rec


# ---------------------------------------------------------------------------
# Price elasticity (raw artifact)
# ---------------------------------------------------------------------------
@app.get("/api/elasticity")
def elasticity() -> dict[str, Any]:
    return load_json("elasticity.json")


# ---------------------------------------------------------------------------
# Pricing simulator
# ---------------------------------------------------------------------------
class PricingRequest(BaseModel):
    discounts: dict[str, float] = Field(
        default_factory=dict,
        description="Price move per category: 0-50 = discount %, negative (-25..0) = price increase %. Categories not listed default to 0.",
    )
    margin_pct: float = Field(default=35.0, ge=1.0, le=95.0, description="Gross margin on base price (%).")
    horizon_weeks: float = Field(default=4.0, ge=1.0, le=52.0, description="Number of weeks to simulate.")


@app.post("/api/simulate/pricing")
def simulate_pricing(req: PricingRequest) -> dict[str, Any]:
    el = load_json("elasticity.json")
    cats = {r["category"] for r in el["by_category"]}
    unknown = set(req.discounts) - cats
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown categories: {sorted(unknown)}")
    return run_pricing_simulation(el, req.discounts, req.margin_pct, req.horizon_weeks)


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
    contact_cost: float = Field(default=0.75, ge=0.0, le=100.0, description="Cost to contact one customer (GBP).")
    margin_pct: float = Field(default=35.0, ge=1.0, le=95.0)


@app.post("/api/simulate/targeting")
def simulate_targeting(req: TargetingRequest) -> dict[str, Any]:
    seg_meta = {x["name"]: x for x in load_json("segments.json")["segments"]}
    scores = load_scores()
    all_segments = sorted(scores["segment"].unique().tolist())
    bad_seg = set(req.segments) - set(all_segments)
    if bad_seg:
        raise HTTPException(status_code=400, detail=f"Unknown segments: {sorted(bad_seg)}")
    bad_band = set(req.risk_bands) - {"Low", "Medium", "High", "Critical"}
    if bad_band:
        raise HTTPException(status_code=400, detail=f"Unknown risk bands: {sorted(bad_band)}")
    return run_targeting_simulation(scores, seg_meta, req.model_dump())


# ---------------------------------------------------------------------------
# Model insights (aggregated)
# ---------------------------------------------------------------------------
@app.get("/api/insights")
def insights() -> dict[str, Any]:
    fc = load_json("forecast.json")
    seg = load_json("segments.json")
    cc = load_json("churn_clv.json")
    el = load_json("elasticity.json")
    eda = load_eda()
    total_series = fc["series"]["Total"]
    return {
        "generated_at": fc["generated_at"],
        "forecast": {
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
        },
        "segmentation": {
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
        },
        "churn": {
            "best_model": cc["churn"]["best_model"],
            "comparison": cc["churn"]["comparison"],
            "feature_importance": cc["churn"]["feature_importance"],
            "risk_bands": cc["churn"]["risk_bands"],
            "calibration": cc["churn"]["calibration"],
            "modeling_setup": cc["modeling_setup"],
        },
        "clv": {
            "best_model": cc["clv"]["best_model"],
            "method": cc["clv"].get("method"),
            "comparison": cc["clv"]["comparison"],
            "feature_importance": cc["clv"]["feature_importance"],
            "segment_clv": cc["clv"]["segment_clv"],
            "total_predicted_clv": cc["clv"]["total_predicted_clv"],
            "avg_predicted_clv": cc["clv"]["avg_predicted_clv"],
        },
        "elasticity": {
            "method": el["method"],
            "overall": el["overall"],
            "by_category": el["by_category"],
            "simulator_note": el["simulator_note"],
        },
        "data": {
            "kpis": eda["kpis"],
            "quality": eda["quality"],
        },
    }


# ---------------------------------------------------------------------------
# Pulse AI assistant (grounded chat over the trained artifacts)
# ---------------------------------------------------------------------------
from .assistant import AssistantError, assistant_status, chat as assistant_chat  # noqa: E402


class AssistantMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class AssistantChatRequest(BaseModel):
    messages: list[AssistantMessage] = Field(min_length=1, max_length=40)
    page: str | None = Field(default=None, max_length=200)


@app.get("/api/assistant/status")
def assistant_status_endpoint() -> dict[str, Any]:
    return assistant_status()


@app.post("/api/assistant/chat")
def assistant_chat_endpoint(req: AssistantChatRequest) -> dict[str, Any]:
    try:
        return assistant_chat([m.model_dump() for m in req.messages], req.page)
    except AssistantError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None


# ---------------------------------------------------------------------------
# Serve built frontend (production) when available
# ---------------------------------------------------------------------------
if DIST.exists():
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    assets_dir = DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        index = DIST / "index.html"
        if index.exists():
            return FileResponse(str(index))
        raise HTTPException(status_code=404, detail="Frontend not built")
