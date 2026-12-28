"""RetailPulse Phase 1 - exports (CSV + management summary PDF) for a workspace version.

Every exporter reads from a resolved :class:`workspaces.WorkspaceVersion`, so the
numbers always match the active workspace version shown in the dashboard.
"""
from __future__ import annotations

import csv
import html
import io
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import workspaces as ws

ROOT = ws.ROOT
SORT_COLS = {
    "churn_prob": "churn_prob",
    "clv_pred": "clv_pred",
    "monetary": "monetary",
    "recency_days": "recency_days",
    "frequency": "frequency",
    "avg_order_value": "avg_order_value",
}


class ExportError(ws.WorkspaceError):
    status_code = 400
    code = "export_error"


def slugify(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", str(name or "")).strip("-").lower()
    return (s or "workspace")[:40]


# ---------------------------------------------------------------------------
# Small formatting helpers
# ---------------------------------------------------------------------------
def money(symbol: str, v: Any, digits: int = 0) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "n/a"
    if not np.isfinite(x):
        return "n/a"
    if abs(x) >= 1e9:
        return f"{symbol}{x / 1e9:,.2f}B"
    return f"{symbol}{x:,.{digits}f}"


def pct(v: Any, digits: int = 1, signed: bool = False) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "n/a"
    if not np.isfinite(x):
        return "n/a"
    return f"{x:+.{digits}f}%" if signed else f"{x:.{digits}f}%"


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _currency(meta: dict[str, Any]) -> tuple[str, str]:
    cfg = meta.get("config") or {}
    return cfg.get("currency", "GBP"), cfg.get("currency_symbol", "£")


# ---------------------------------------------------------------------------
# CSV: forecasting
# ---------------------------------------------------------------------------
def resolve_series(categories: list[str], name: str) -> str:
    for c in categories:
        if str(c).lower() == str(name).lower():
            return c
    raise ws.WorkspaceNotFound(f"Unknown series '{name}'. Available: {categories}")


def forecast_csv(fc: dict[str, Any], series: str | None = None) -> str:
    present = list(fc.get("series", {}).keys())
    if series is not None:
        names = [resolve_series(present, series)]
    else:
        names = (["Total"] if "Total" in present else []) + [n for n in present if n != "Total"]

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["series", "week", "kind", "actual", "point", "p10", "p90"])
    for name in names:
        s = fc["series"][name]
        for r in s.get("history", []):
            w.writerow([name, r.get("week"), "history", r.get("actual"), "", "", ""])
        for r in s.get("holdout", []):
            w.writerow([name, r.get("week"), "backtest", r.get("actual"), r.get("predicted"), "", ""])
        for r in s.get("future", []):
            w.writerow([name, r.get("week"), "forecast", "", r.get("predicted"), r.get("lower"), r.get("upper")])
    return "\ufeff" + buf.getvalue()


# ---------------------------------------------------------------------------
# CSV: segments
# ---------------------------------------------------------------------------
def segments_csv(seg: dict[str, Any], scores: pd.DataFrame) -> str:
    cols = [
        "record_type", "cluster_name", "customer_id", "segment", "description", "action",
        "customers", "share_pct", "revenue", "revenue_share_pct", "avg_recency_days",
        "avg_frequency", "avg_monetary", "avg_order_value", "r_score", "f_score", "m_score",
        "recency_days", "frequency", "monetary", "country", "churn_prob", "clv_pred", "risk_band",
    ]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(cols)
    for s in seg.get("segments", []):
        w.writerow([
            "summary", s.get("name"), "", "", s.get("description"), s.get("action"),
            s.get("customers"), s.get("share_pct"), s.get("revenue"), s.get("revenue_share_pct"),
            s.get("avg_recency_days"), s.get("avg_frequency"), s.get("avg_monetary"),
            s.get("avg_order_value"), s.get("r_score"), s.get("f_score"), s.get("m_score"),
            "", "", "", "", "", "", "",
        ])
    if len(scores):
        order = scores.sort_values(["segment", "clv_pred"], ascending=[True, False]) if "clv_pred" in scores.columns else scores
        for r in order.itertuples(index=False):
            w.writerow([
                "customer", "", int(r.customer_id) if not pd.isna(r.customer_id) else "", r.segment, "", "",
                "", "", "", "", "", "", "", "", r.r_score, r.f_score, r.m_score,
                r.recency_days, r.frequency, round(float(r.monetary), 2), r.country,
                round(float(r.churn_prob), 4), round(float(r.clv_pred), 2), r.risk_band,
            ])
    return "\ufeff" + buf.getvalue()


# ---------------------------------------------------------------------------
# CSV: customers / priority targets
# ---------------------------------------------------------------------------
def filter_customers(
    scores: pd.DataFrame,
    *,
    segment: str | None = None,
    risk_band: str | None = None,
    country: str | None = None,
    min_churn: float | None = None,
    max_churn: float | None = None,
    min_clv: float | None = None,
    search: str | None = None,
    sort: str = "churn_prob",
    order: str = "desc",
) -> pd.DataFrame:
    if sort not in SORT_COLS:
        raise ExportError(f"sort must be one of {list(SORT_COLS)}")
    s = scores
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
    return s.sort_values(SORT_COLS[sort], ascending=(order == "asc"))


CUSTOMER_EXPORT_COLS = [
    "customer_id", "segment", "risk_band", "churn_prob", "clv_pred", "monetary", "frequency",
    "recency_days", "country", "priority_winback", "r_score", "f_score", "m_score",
    "avg_order_value", "orders_last_90d", "spend_last_90d",
]


def priority_winback_mask(scores: pd.DataFrame) -> pd.Series:
    """Same rule as the pipeline's priority win-back table: high churn risk + above-median historic spend."""
    if scores.empty:
        return pd.Series([], dtype=bool, index=scores.index)
    med = float(scores["monetary"].median())
    return (scores["churn_prob"] >= 0.6) & (scores["monetary"] >= med)


def customers_csv(scores: pd.DataFrame, *, only_targets: bool = False, **filters: Any) -> str:
    s = filter_customers(scores, **filters)
    flag = priority_winback_mask(scores)
    s = s.assign(priority_winback=flag.reindex(s.index).fillna(False).astype(bool))
    if only_targets:
        s = s.loc[s["priority_winback"]].sort_values("clv_pred", ascending=False)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(CUSTOMER_EXPORT_COLS)
    for r in s.itertuples(index=False):
        w.writerow([
            int(r.customer_id), r.segment, r.risk_band, round(float(r.churn_prob), 4),
            round(float(r.clv_pred), 2), round(float(r.monetary), 2), int(r.frequency),
            int(r.recency_days), r.country, "yes" if bool(r.priority_winback) else "no",
            int(r.r_score), int(r.f_score), int(r.m_score),
            round(float(r.avg_order_value), 2), round(float(r.orders_last_90d or 0), 1),
            round(float(r.spend_last_90d or 0), 2),
        ])
    return "\ufeff" + buf.getvalue()


# ---------------------------------------------------------------------------
# CSV: scenario (pricing / targeting) - explicit request body, sectioned CSV
# ---------------------------------------------------------------------------
def _w(w: Any, row: list[Any]) -> None:
    w.writerow(["" if v is None else v for v in row])


def pricing_scenario_csv(workspace_name: str, result: dict[str, Any], currency: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    _w(w, [f"RetailPulse pricing scenario - {workspace_name} (currency {currency})"])
    _w(w, ["generated_at", _iso_now()])
    _w(w, [])
    _w(w, ["[inputs]"])
    _w(w, ["key", "value"])
    _w(w, ["margin_pct", result["inputs"]["margin_pct"]])
    _w(w, ["horizon_weeks", result["inputs"]["horizon_weeks"]])
    for cat in sorted(result["inputs"].get("discounts") or {}):
        _w(w, [f"price_move_pct:{cat}", result["inputs"]["discounts"][cat]])
    _w(w, [])
    _w(w, ["[category_results]"])
    cols = ["category", "elasticity", "elasticity_confidence", "discount_pct", "price_multiplier", "units_multiplier",
            "base_revenue", "new_revenue", "revenue_delta", "revenue_delta_pct", "base_profit", "new_profit",
            "profit_delta", "profit_delta_pct", "units_delta_pct", "margin_after_discount_pct"]
    _w(w, cols)
    for r in result["by_category"]:
        _w(w, [r.get(c) for c in cols])
    _w(w, [])
    _w(w, ["[total]"])
    _w(w, ["metric", "value"])
    for k, v in result["total"].items():
        _w(w, [k, v])
    _w(w, [])
    _w(w, ["[uniform_discount_curve]"])
    ccols = ["discount_pct", "revenue", "profit", "revenue_delta_pct", "profit_delta_pct"]
    _w(w, ccols)
    for r in result["uniform_curve"]:
        _w(w, [r.get(c) for c in ccols])
    _w(w, [])
    _w(w, ["[profit_optimal_price_moves]"])
    ocols = ["category", "elasticity", "recommended_price_change_pct", "action", "profit_delta", "profit_delta_pct",
             "revenue_delta_pct", "units_delta_pct"]
    _w(w, ocols)
    for r in result["optimal"]["per_category"]:
        _w(w, [r.get(c) for c in ocols])
    _w(w, ["[profit_optimal_summary]"])
    for k in ("base_total_profit", "optimal_total_profit", "profit_uplift", "profit_uplift_pct", "search_range"):
        _w(w, [k, result["optimal"].get(k)])
    _w(w, [])
    _w(w, ["[note]"])
    _w(w, [result.get("note", "")])
    return "\ufeff" + buf.getvalue()


_TARGET_METRICS = [
    "customers", "avg_churn_prob", "avg_clv", "historic_revenue", "expected_incremental_revenue",
    "gross_margin", "discount_cost", "contact_cost_total", "net_incremental_profit", "roi_pct",
]


def targeting_scenario_csv(workspace_name: str, result: dict[str, Any], currency: str) -> str:
    a = result["assumptions"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    _w(w, [f"RetailPulse targeting scenario - {workspace_name} (currency {currency})"])
    _w(w, ["generated_at", _iso_now()])
    _w(w, [])
    _w(w, ["[inputs]"])
    _w(w, ["key", "value"])
    for k in ("segments", "risk_bands", "min_churn", "max_customers", "retention_lift_pct",
              "offer_discount_pct", "contact_cost", "margin_pct"):
        v = a.get(k)
        if isinstance(v, list):
            v = "|".join(str(x) for x in v)
        _w(w, [k, v])
    _w(w, ["eligible_customers", result["eligible_customers"]])
    _w(w, [])
    _w(w, ["[targeted_vs_blast]"])
    _w(w, ["scenario"] + _TARGET_METRICS)
    _w(w, ["targeted"] + [result["targeted"].get(k) for k in _TARGET_METRICS])
    _w(w, ["contact_everyone_eligible"] + [result["eligible_all"].get(k) for k in _TARGET_METRICS])
    _w(w, [])
    _w(w, ["[by_segment]"])
    _w(w, ["segment", "share_pct", "color"] + _TARGET_METRICS)
    for r in result["by_segment"]:
        _w(w, [r.get("segment"), r.get("share_pct"), r.get("color")] + [r.get(k) for k in _TARGET_METRICS])
    _w(w, [])
    _w(w, ["[sensitivity]"])
    _w(w, ["retention_lift_pct", "net_incremental_profit", "roi_pct"])
    for r in result["sensitivity"]:
        _w(w, [r.get("retention_lift_pct"), r.get("net_incremental_profit"), r.get("roi_pct")])
    _w(w, [])
    _w(w, ["[assumption_note]"])
    _w(w, [a.get("model", "")])
    return "\ufeff" + buf.getvalue()


# ---------------------------------------------------------------------------
# Management summary report model (PDF + HTML fallback share this)
# ---------------------------------------------------------------------------
_AVAIL_LABEL = {True: "Available", False: "Unavailable"}


def build_report(ctx: ws.WorkspaceVersion, meta: dict[str, Any], generated_at: str | None = None) -> dict[str, Any]:
    sym_code, sym = _currency(meta)
    manifest = ctx.manifest or {}
    eda = ws.ws_processed_json_optional(ctx, "eda_summary.json") or {}
    k = eda.get("kpis") or {}
    q = eda.get("quality") or {}
    source = meta.get("source") or {}
    cats = meta.get("categories") or eda.get("revenue_by_category") or []
    if cats and isinstance(cats[0], dict):
        cats = [c["category"] for c in cats]
    sections: list[dict[str, Any]] = []

    def avail(key: str) -> bool:
        return bool((manifest.get(key) or {}).get("available", False))

    def reason(key: str) -> str:
        return str((manifest.get(key) or {}).get("reason") or "Not available for this dataset.")

    # ---- Header facts -----------------------------------------------------
    rows_clean = q.get("rows_clean") or (meta.get("counts") or {}).get("rows_clean")
    rows_raw = q.get("rows_raw") or (meta.get("counts") or {}).get("rows_raw") or source.get("rows_raw")
    header_table = {
        "columns": ["Field", "Value"],
        "rows": [
            ["Workspace", str(meta.get("name") or ctx.workspace_id)],
            ["Version", str(ctx.version)],
            ["Dataset", str(source.get("dataset_label") or meta.get("name") or "—")],
            ["Kind", {"demo": "Built-in demo", "uploaded": "Uploaded data", "sample": "Synthetic sample"}.get(meta.get("kind", ""), str(meta.get("kind") or "—"))],
            ["Period", f"{k.get('date_start', '—')} to {k.get('date_end', '—')}"],
            ["Rows", f"{int(rows_clean):,} clean of {int(rows_raw):,} raw" if rows_clean and rows_raw else "—"],
            ["Currency", f"{sym_code} ({sym.strip()})"],
            ["Categories", ", ".join(map(str, cats)) if cats else "—"],
            ["Generated", generated_at or _iso_now()],
        ],
    }

    # ---- 1. Snapshot ------------------------------------------------------
    if eda:
        kpi_table = {
            "columns": ["KPI", "Value"],
            "rows": [
                ["Total revenue", money(sym, k.get("total_revenue"))],
                ["Orders", f"{int(k.get('total_orders') or 0):,}"],
                ["Identified customers", f"{int(k.get('total_customers') or 0):,}"],
                ["Products", f"{int(k.get('total_products') or 0):,}"],
                ["Units sold", f"{int(k.get('total_units') or 0):,}"],
                ["Average order value", money(sym, k.get("avg_order_value"), 2)],
                ["Revenue per customer", money(sym, k.get("avg_revenue_per_customer"), 2)],
                ["YoY revenue growth", f"{pct(k.get('yoy_growth_pct'), 2, signed=True)} ({k.get('yoy_window', 'n/a')})"],
                ["Returning-customer order share", pct(k.get("returning_customer_share_pct"), 2)],
                ["Countries", f"{int(k.get('total_countries') or 0):,}"],
            ],
        }
        top_cat = {
            "columns": ["Category", "Revenue", "Share", "Orders"],
            "rows": [
                [c["category"], money(sym, c.get("revenue")), pct(c.get("share_pct")), f"{int(c.get('orders') or 0):,}"]
                for c in (eda.get("revenue_by_category") or [])[:10]
            ],
        }
        sections.append({
            "heading": "1. Business snapshot",
            "paragraphs": [],
            "tables": [kpi_table, top_cat],
            "bullets": [],
        })
    else:
        sections.append({"heading": "1. Business snapshot", "paragraphs": ["Overview data is not available."], "tables": [], "bullets": []})

    # ---- 2. Forecast ------------------------------------------------------
    sec: dict[str, Any] = {"heading": "2. Demand forecast"}
    if avail("forecast"):
        fc = ws.ws_json_optional(ctx, "forecast.json") or {}
        total = (fc.get("series") or {}).get("Total") or {}
        comp = fc.get("comparison") or {}
        best = fc.get("best_model")
        bm = comp.get(best, {})
        fut = total.get("future") or []
        horizon = fc.get("future_horizon_weeks") or len(fut)
        total_fut = sum(float(f.get("predicted") or 0) for f in fut)
        sec["paragraphs"] = [
            f"Target: {fc.get('target', 'Weekly revenue')}. Best holdout model: {best} "
            f"(WMAPE {pct(bm.get('wmape'), 2)}, MAE {money(sym, bm.get('mae'))}, RMSE {money(sym, bm.get('rmse'))}).",
            f"History {fc.get('n_weeks_history', 0)} complete weeks; holdout "
            f"{(fc.get('holdout') or {}).get('weeks', 0)} weeks ({(fc.get('holdout') or {}).get('start')} to {(fc.get('holdout') or {}).get('end')}); "
            f"forecast horizon {horizon} weeks. Predicted total for the horizon: {money(sym, total_fut)} "
            f"(average {money(sym, total_fut / len(fut) if fut else 0)} per week).",
            "Forecast intervals are an 80% prediction band (P10–P90) and widen with the horizon; treat them as planning ranges, not guarantees.",
        ]
        sec["tables"] = [
            {
                "title": "Holdout comparison",
                "columns": ["Model", "WMAPE", "MAE", "RMSE"],
                "rows": [[n, pct(v.get("wmape"), 2), money(sym, v.get("mae")), money(sym, v.get("rmse"))] for n, v in comp.items()],
            },
            {
                "title": f"Next {horizon} weeks - Total",
                "columns": ["Week starting", "Forecast", "P10", "P90"],
                "rows": [[f.get("week"), money(sym, f.get("predicted")), money(sym, f.get("lower")), money(sym, f.get("upper"))] for f in fut],
            },
            {
                "title": "By series",
                "columns": ["Series", "Holdout WMAPE", "Horizon total"],
                "rows": [
                    [n, pct((v.get("metrics") or {}).get("wmape"), 2), money(sym, sum(float(x.get("predicted") or 0) for x in (v.get("future") or [])))]
                    for n, v in (fc.get("series") or {}).items()
                ],
            },
        ]
        sec["bullets"] = [f"Forecast note: {w}" for w in ((manifest.get("forecast") or {}).get("warnings") or [])]
    else:
        sec["paragraphs"] = [f"Not available for this dataset: {reason('forecast')}"]
        sec["tables"] = []
        sec["bullets"] = []
    sections.append(sec)

    # ---- 3. Segments ------------------------------------------------------
    sec = {"heading": "3. Customer segments"}
    if avail("segments"):
        seg = ws.ws_json_optional(ctx, "segments.json") or {}
        sec["paragraphs"] = [
            f"K-means on RFM features ({', '.join(seg.get('features') or [])}); chosen k={seg.get('k')} "
            f"(silhouette {seg.get('silhouette')}); snapshot {seg.get('snapshot_date')}; "
            f"{int(seg.get('total_customers') or 0):,} identified customers."
        ]
        sec["tables"] = [{
            "title": "Segment highlights",
            "columns": ["Segment", "Customers", "Share", "Avg spend", "Revenue share", "Recommended action"],
            "rows": [
                [s["name"], f"{int(s.get('customers') or 0):,}", pct(s.get("share_pct")),
                 money(sym, s.get("avg_monetary")), pct(s.get("revenue_share_pct")), s.get("action", "")]
                for s in (seg.get("segments") or [])
            ],
        }]
        sec["bullets"] = []
    else:
        sec["paragraphs"] = [f"Not available for this dataset: {reason('segments')}"]
        sec["tables"] = []
        sec["bullets"] = []
    sections.append(sec)

    # ---- 4. Churn & CLV ---------------------------------------------------
    sec = {"heading": "4. Churn risk and customer lifetime value"}
    if avail("churn_clv"):
        cc = ws.ws_json_optional(ctx, "churn_clv.json") or {}
        ch = cc.get("churn") or {}
        clv = cc.get("clv") or {}
        setup = cc.get("modeling_setup") or {}
        cbm = (ch.get("comparison") or {}).get(ch.get("best_model"), {})
        clv_bm = (clv.get("comparison") or {}).get(clv.get("best_model"), {})
        months = setup.get("outcome_months") or 12
        sec["paragraphs"] = [
            f"Churn model: {ch.get('best_model')} (holdout ROC-AUC {cbm.get('roc_auc', 0):.3f}, PR-AUC {cbm.get('pr_auc', 0):.3f}, "
            f"Brier {cbm.get('brier', 0):.3f}, recall@top20% {cbm.get('recall_top20pct', 0):.3f}). "
            f"Trained on {int(setup.get('train_customers') or 0):,} customers, tested on {int(setup.get('test_customers') or 0):,}; "
            f"feature window {setup.get('feature_window')}; label window {setup.get('label_window')}.",
            f"CLV model: {clv.get('best_model')} ({clv.get('method', '')}). Predicted CLV over the next {months} months: "
            f"total {money(sym, clv.get('total_predicted_clv'))}, average {money(sym, clv.get('avg_predicted_clv'), 2)} per customer "
            f"(holdout MAE {money(sym, clv_bm.get('mae'), 2)}, R2 {clv_bm.get('r2', 0):.3f}).",
        ]
        sec["tables"] = [{
            "title": "Risk bands",
            "columns": ["Band", "Customers", "Share", "Avg churn prob", "Avg predicted CLV", "Historic revenue"],
            "rows": [
                [b["band"], f"{int(b.get('customers') or 0):,}", pct(b.get("share_pct")),
                 pct(float(b.get("avg_churn_prob") or 0) * 100), money(sym, b.get("avg_clv"), 2), money(sym, b.get("historic_revenue"))]
                for b in (ch.get("risk_bands") or [])
            ],
        }]
        targets = cc.get("priority_winback_targets") or []
        if targets:
            sec["tables"].append({
                "title": "Priority win-back targets (churn probability >= 0.6 and above-median historic spend)",
                "columns": ["Customer", "Segment", "Churn prob", "Predicted CLV", "Historic spend", "Recency (days)"],
                "rows": [
                    [f"#{t.get('customer_id')}", t.get("segment"), pct(float(t.get("churn_prob") or 0) * 100),
                     money(sym, t.get("clv_pred")), money(sym, t.get("monetary")), t.get("recency_days")]
                    for t in targets[:10]
                ],
            })
        sec["bullets"] = [f"Churn & CLV note: {w}" for w in ((manifest.get("churn_clv") or {}).get("warnings") or [])]
    else:
        sec["paragraphs"] = [f"Not available for this dataset: {reason('churn_clv')}"]
        sec["tables"] = []
        sec["bullets"] = []
    sections.append(sec)

    # ---- 5. Elasticity ----------------------------------------------------
    sec = {"heading": "5. Price elasticity"}
    if avail("elasticity"):
        el = ws.ws_json_optional(ctx, "elasticity.json") or {}
        ov = el.get("overall") or {}
        sec["paragraphs"] = [
            f"Pooled within-item elasticity {ov.get('elasticity', 0):.3f} "
            f"(SE {ov.get('se') if ov.get('se') is not None else 'n/a'}, t {ov.get('t_stat') if ov.get('t_stat') is not None else 'n/a'}; "
            f"{int(ov.get('n_obs') or 0):,} item-weeks, {int(ov.get('n_items') or 0):,} products). "
            "Negative means demand falls when price rises. Estimates come from historical price variation and are clipped to [-4, -0.5] for simulation."
        ]
        sec["tables"] = [{
            "title": "Category elasticities",
            "columns": ["Category", "Elasticity used", "Confidence", "Products", "Base weekly revenue (last 4 weeks)"],
            "rows": [
                [c["category"], f"{float(c.get('elasticity') or 0):.2f}", c.get("confidence", ""), c.get("n_items", ""),
                 money(sym, (el.get("base_weekly_revenue_last4w") or {}).get(c["category"]))]
                for c in (el.get("by_category") or [])
            ],
        }]
        excluded = el.get("excluded_categories") or []
        sec["bullets"] = [
            f"Excluded category {x.get('category')}: {x.get('reason')}" for x in excluded
        ]
    else:
        sec["paragraphs"] = [f"Not available for this dataset: {reason('elasticity')}"]
        sec["tables"] = []
        sec["bullets"] = []
    sections.append(sec)

    # ---- 6. Limitations & responsible use ---------------------------------
    lim_bullets: list[str] = []
    for key in ws.CONDITIONAL_MODULES:
        entry = manifest.get(key) or {}
        if not entry.get("available", False):
            lim_bullets.append(f"{ws.MODULE_LABELS[key]} unavailable: {entry.get('reason') or 'not enough data'}")
        for w in entry.get("warnings") or []:
            lim_bullets.append(f"{ws.MODULE_LABELS[key]}: {w}")
    lim_bullets += [
        "Figures describe patterns in this workspace's historical sales data; they are estimates, not causal or financial guarantees.",
        "Churn means no purchase in the configured outcome window; customers can be misclassified at the margin. Review calibration before acting.",
        "Forecast and CLV prediction bands reflect historical variability; promotions, stock-outs or market shifts are not modelled.",
        "Pricing and targeting simulations are hypothetical constant-parameter scenarios; check the stated assumptions before using them for decisions.",
        "Uploaded and sample data stay on this machine under data/workspaces; only the active workspace digest is sent to the configured Pulse AI provider when you chat.",
    ]
    sections.append({"heading": "6. Limitations and responsible use", "paragraphs": [], "tables": [], "bullets": lim_bullets})

    # ---- Appendix ---------------------------------------------------------
    app_tables: list[dict[str, Any]] = []
    if manifest:
        app_tables.append({
            "title": "Module availability (active version)",
            "columns": ["Module", "Status", "Reason / warnings"],
            "rows": [
                [ws.MODULE_LABELS.get(key, key), _AVAIL_LABEL[bool((manifest.get(key) or {}).get("available", False))],
                 "; ".join(([str((manifest.get(key) or {}).get("reason"))] if not (manifest.get(key) or {}).get("available", False) else [])
                          + [str(w) for w in ((manifest.get(key) or {}).get("warnings") or [])]) or "—"]
                for key in ws.MODULE_LABELS
            ],
        })
    if q:
        app_tables.append({
            "title": "Data quality counters (step 1)",
            "columns": ["Counter", "Rows"],
            "rows": [
                ["Raw rows", f"{int(q.get('rows_raw') or 0):,}"],
                ["Clean rows", f"{int(q.get('rows_clean') or 0):,}"],
                ["Duplicate rows removed", f"{int(q.get('duplicates_removed') or 0):,}"],
                ["Cancellations / returns removed", f"{int(q.get('cancelled_removed') or 0):,}"],
                ["Invalid date rows removed", f"{int(q.get('invalid_date_removed') or 0):,}"],
                ["Non-product rows removed", f"{int(q.get('non_product_removed') or 0):,}"],
                ["Non-positive quantity rows removed", f"{int(q.get('nonpositive_qty_removed') or 0):,}"],
                ["Non-positive price rows removed", f"{int(q.get('nonpositive_price_removed') or 0):,}"],
                ["Clean rows without customer ID", f"{int(q.get('missing_customer_rows_clean') or 0):,}"],
                ["Revenue share without customer ID", pct(q.get("missing_customer_revenue_share_pct"))],
            ],
        })
    ms = meta.get("mapping_summary")
    if ms:
        app_tables.append({
            "title": "Column mapping used",
            "columns": ["Canonical field", "Uploaded column"],
            "rows": [[m.get("label") or m.get("field"), m.get("column") or "—"] for m in ms],
        })
    sections.append({"heading": "Appendix - data quality, availability and mapping", "paragraphs": [], "tables": app_tables, "bullets": []})

    return {
        "title": f"Management summary - {meta.get('name') or ctx.workspace_id}",
        "subtitle": "RetailPulse analytics report",
        "currency": sym_code,
        "generated_at": generated_at or _iso_now(),
        "header": header_table,
        "sections": sections,
    }


# ---------------------------------------------------------------------------
# PDF rendering (ReportLab) with print-optimised HTML fallback
# ---------------------------------------------------------------------------
_FONT_NAMES: tuple[str, str] | None = None


def _ensure_fonts() -> tuple[str, str] | None:
    """Register a Unicode TTF pair once (for currency symbols such as ₹); None -> Helvetica."""
    global _FONT_NAMES
    if _FONT_NAMES is not None:
        return _FONT_NAMES or None
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except Exception:  # noqa: BLE001
        _FONT_NAMES = ("", "")
        return None
    winfonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = [
        (winfonts / "segoeui.ttf", winfonts / "segoeuib.ttf"),
        (winfonts / "arial.ttf", winfonts / "arialbd.ttf"),
        (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
        (Path("/Library/Fonts/Arial.ttf"), Path("/Library/Fonts/Arial Bold.ttf")),
    ]
    for regular, bold in candidates:
        if regular.is_file() and bold.is_file():
            try:
                pdfmetrics.registerFont(TTFont("RPText", str(regular)))
                pdfmetrics.registerFont(TTFont("RPText-Bold", str(bold)))
                _FONT_NAMES = ("RPText", "RPText-Bold")
                return _FONT_NAMES
            except Exception:  # noqa: BLE001
                continue
    _FONT_NAMES = ("", "")
    return None


def _safe_text(s: Any, unicode_ok: bool, sym_code: str) -> str:
    t = str(s if s is not None else "")
    if unicode_ok:
        return t
    out = []
    for ch in t:
        try:
            ch.encode("latin-1")
            out.append(ch)
        except UnicodeEncodeError:
            if ch in ("₹", "₽", "₩", "₺", "₪", "₫", "฿", "₴", "₦", "₱"):
                out.append(sym_code)
            elif ch in ("—", "–"):
                out.append("-")
            elif ch in ("’", "‘"):
                out.append("'")
            elif ch in ("“", "”"):
                out.append('"')
            elif ch == "…":
                out.append("...")
            elif ch == "×":
                out.append("x")
            else:
                out.append("?")
    return "".join(out)


def pdf_available() -> bool:
    try:
        import reportlab  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def render_pdf(model: dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    fonts = _ensure_fonts()
    unicode_ok = fonts is not None
    regular, bold = fonts if fonts else ("Helvetica", "Helvetica-Bold")
    sym_code = model.get("currency", "")

    def T(v: Any) -> str:
        return _safe_text(v, unicode_ok, sym_code)

    def esc(v: Any) -> str:
        return html.escape(T(v), quote=False)

    styles = getSampleStyleSheet()
    navy = colors.HexColor("#0f2a4a")
    accent = colors.HexColor("#1f6feb")
    grey = colors.HexColor("#5b6776")
    light = colors.HexColor("#eef2f7")
    body = ParagraphStyle("RPBody", parent=styles["BodyText"], fontName=regular, fontSize=8.8, leading=12.4,
                          textColor=colors.HexColor("#1c2430"), spaceAfter=4)
    small = ParagraphStyle("RPSmall", parent=body, fontSize=7.2, leading=9.6, textColor=grey)
    title = ParagraphStyle("RPTitle", parent=styles["Title"], fontName=bold, fontSize=19, leading=23,
                           textColor=navy, alignment=0, spaceAfter=2)
    subtitle = ParagraphStyle("RPSubtitle", parent=body, fontName=regular, fontSize=10.5, leading=14,
                              textColor=accent, spaceAfter=8)
    h1 = ParagraphStyle("RPH1", parent=styles["Heading2"], fontName=bold, fontSize=12, leading=15,
                        textColor=navy, spaceBefore=8, spaceAfter=4)
    h2 = ParagraphStyle("RPH2", parent=body, fontName=bold, fontSize=9.4, leading=12.4, textColor=navy,
                        spaceBefore=4, spaceAfter=2)
    bullet = ParagraphStyle("RPBullet", parent=body, leftIndent=9, bulletIndent=1, spaceAfter=2.2)
    cell = ParagraphStyle("RPCell", parent=body, fontSize=7.3, leading=9.4, spaceAfter=0)
    cell_r = ParagraphStyle("RPCellR", parent=cell, alignment=2)
    head = ParagraphStyle("RPHead", parent=cell, fontName=bold, fontSize=7.3, leading=9.2, textColor=colors.white)

    story: list[Any] = []
    story.append(Paragraph(esc(model["title"]), title))
    story.append(Paragraph(esc(f"{model['subtitle']}  |  Currency {sym_code}  |  Generated {model['generated_at']}"), subtitle))
    if unicode_ok:
        pass
    else:
        story.append(Paragraph(esc("Unicode font unavailable: non-Latin currency symbols are shown using their currency code."), small))

    def add_table(spec: dict[str, Any], repeat: bool = True) -> None:
        if spec.get("title"):
            story.append(Paragraph(esc(spec["title"]), h2))
        cols = spec.get("columns") or []
        rows = spec.get("rows") or []
        if not cols:
            return
        # Right-align numeric-looking columns
        numeric = []
        for i, _ in enumerate(cols):
            vals = [str(r[i]) for r in rows if i < len(r) and r[i] not in (None, "", "—")]
            numeric.append(bool(vals) and all(re.fullmatch(r"[+\-]?[£$€¥₹A-Za-z]*[\d,.\s%]+|n/a|—", v) for v in vals))
        data = [[Paragraph(esc(c), head) for c in cols]]
        for r in rows:
            data.append([Paragraph(esc(r[i] if i < len(r) else ""), cell_r if numeric[i] else cell) for i in range(len(cols))])
        if len(data) == 1:
            data.append([Paragraph("—", cell) for _ in cols])
        width = 178 * mm
        n = len(cols)
        if n == 2:
            ratios = [0.38, 0.62]
        elif n == 3:
            ratios = [0.3, 0.3, 0.4]
        elif n == 4:
            ratios = [0.34, 0.18, 0.22, 0.26]
        elif n == 5:
            ratios = [0.26, 0.16, 0.14, 0.2, 0.24]
        else:
            ratios = [max(0.1, 1.0 / n)] * n
        if n == 5 and any("action" in str(c).lower() for c in cols):
            ratios = [0.19, 0.1, 0.09, 0.17, 0.2, 0.25] if False else [0.18, 0.1, 0.09, 0.16, 0.12, 0.35]
        if n == 6 and any("action" in str(c).lower() for c in cols):
            ratios = [0.18, 0.1, 0.09, 0.16, 0.12, 0.35]
        tbl = Table(data, colWidths=[width * x for x in ratios], repeatRows=1 if repeat else 0)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), navy),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), bold),
            ("FONTSIZE", (0, 0), (-1, 0), 7.4),
            ("FONTNAME", (0, 1), (-1, -1), regular),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#d5dce6")),
        ]
        for ri in range(1, len(data)):
            if ri % 2 == 0:
                style.append(("BACKGROUND", (0, ri), (-1, ri), light))
        tbl.setStyle(TableStyle(style))
        story.append(tbl)
        story.append(Spacer(1, 3.2 * mm))

    story.append(Paragraph("Report facts", h1))
    add_table(model["header"])

    for sec in model["sections"]:
        story.append(Paragraph(esc(sec["heading"]), h1))
        for p in sec.get("paragraphs") or []:
            story.append(Paragraph(esc(p), body))
        for t in sec.get("tables") or []:
            add_table(t)
        if sec.get("bullets"):
            for b in sec["bullets"]:
                story.append(Paragraph(esc(b), bullet, bulletText="•"))
        story.append(Spacer(1, 2 * mm))

    class NumberedCanvas:
        pass  # replaced below by canvasmaker factory

    from reportlab.pdfgen import canvas as _canvas

    class _Numbered(_canvas.Canvas):
        def __init__(self, *args: Any, **kwargs: Any):
            super().__init__(*args, **kwargs)
            self._saved: list[dict[str, Any]] = []

        def showPage(self) -> None:  # noqa: N802
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total = len(self._saved)
            for state in self._saved:
                self.__dict__.update(state)
                self.setFont(regular, 7)
                self.setFillColor(grey)
                self.drawString(16 * mm, 10 * mm, T(f"RetailPulse management summary - {model['title'].split(' - ', 1)[-1]}"))
                self.drawRightString(194 * mm, 10 * mm, T(f"Page {self._pageNumber} of {total}"))
                self.setStrokeColor(colors.HexColor("#d5dce6"))
                self.setLineWidth(0.4)
                self.line(16 * mm, 13 * mm, 194 * mm, 13 * mm)
                super().showPage()
            super().save()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=15 * mm, bottomMargin=17 * mm,
        title=T(model["title"]), author="RetailPulse", subject="Management summary",
    )
    doc.build(story, canvasmaker=_Numbered)
    return buf.getvalue()


def render_html(model: dict[str, Any]) -> str:
    """Print-optimised HTML equivalent of the report (used if ReportLab is not installed)."""
    e = html.escape

    def table(spec: dict[str, Any]) -> str:
        cols = spec.get("columns") or []
        rows = spec.get("rows") or []
        px = "".join(f"<th>{e(str(c))}</th>" for c in cols)
        bx = "".join("<tr>" + "".join(f"<td>{e(str(r[i] if i < len(r) else ''))}</td>" for i in range(len(cols))) + "</tr>" for r in rows)
        t = f"<h3>{e(str(spec['title']))}</h3>" if spec.get("title") else ""
        return f"{t}<table><thead><tr>{px}</tr></thead><tbody>{bx}</tbody></table>"

    parts: list[str] = []
    for sec in model["sections"]:
        parts.append(f"<section><h2>{e(sec['heading'])}</h2>")
        for p in sec.get("paragraphs") or []:
            parts.append(f"<p>{e(p)}</p>")
        for t in sec.get("tables") or []:
            parts.append(table(t))
        if sec.get("bullets"):
            parts.append("<ul>" + "".join(f"<li>{e(b)}</li>" for b in sec["bullets"]) + "</ul>")
        parts.append("</section>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{e(model['title'])}</title>
<style>
@page {{ size: A4; margin: 16mm; }}
body {{ font-family: -apple-system, 'Segoe UI', Arial, sans-serif; color: #1c2430; max-width: 900px; margin: 24px auto; padding: 0 18px; font-size: 13px; line-height: 1.45; }}
h1 {{ color: #0f2a4a; font-size: 26px; margin: 0 0 4px; }}
.sub {{ color: #1f6feb; margin: 0 0 18px; }}
h2 {{ color: #0f2a4a; font-size: 17px; border-bottom: 2px solid #1f6feb; padding-bottom: 4px; margin-top: 26px; }}
h3 {{ color: #0f2a4a; font-size: 13.5px; margin: 14px 0 6px; }}
table {{ width: 100%; border-collapse: collapse; margin: 6px 0 14px; font-size: 12px; }}
th {{ background: #0f2a4a; color: #fff; text-align: left; padding: 6px 8px; }}
td {{ padding: 5px 8px; border-bottom: 1px solid #d5dce6; vertical-align: top; }}
tr:nth-child(even) td {{ background: #eef2f7; }}
ul {{ margin: 4px 0 10px 18px; }}
@media print {{ body {{ max-width: none; margin: 0; }} section {{ break-inside: avoid-page; }} }}
</style></head><body>
<h1>{e(model['title'])}</h1>
<p class="sub">{e(model['subtitle'])} &middot; Currency {e(model['currency'])} &middot; Generated {e(model['generated_at'])}</p>
<h2>Report facts</h2>{table(model['header'])}
{''.join(parts)}
</body></html>"""


def report_bytes(ctx: ws.WorkspaceVersion, meta: dict[str, Any]) -> tuple[bytes, str, str]:
    """Return (payload, media_type, file_extension) - PDF when ReportLab is present, else HTML."""
    model = build_report(ctx, meta)
    if pdf_available():
        try:
            return render_pdf(model), "application/pdf", "pdf"
        except Exception:  # noqa: BLE001 - never fail the download because of a font/rendering issue
            pass
    return render_html(model).encode("utf-8"), "text/html; charset=utf-8", "html"
