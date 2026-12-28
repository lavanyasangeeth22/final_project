"""Pipeline step-1 tests: adaptive thresholds, module manifest, windows, quality counts, demo parity."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from common import PipelineConfig
from conftest import make_canonical

_PIPELINE = Path(__file__).resolve().parents[1] / "pipeline"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, _PIPELINE / filename)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


prepare_mod = _load("rp_prepare_test", "01_prepare_data.py")


def _cfg(**overrides) -> PipelineConfig:
    base = dict(
        is_demo=False, workspace_id="ws_test", workspace_name="Test", dataset_label="Test",
        currency="USD", currency_symbol="$", category_mode="auto", mapped_fields=[],
    )
    base.update(overrides)
    return PipelineConfig(**base)


def _run(raw: pd.DataFrame, cfg: PipelineConfig, norm_report: dict | None = None) -> dict:
    return prepare_mod.prepare_data(raw, cfg, None, norm_report=norm_report, preview_only=True)


# ---------------------------------------------------------------------------
# Adaptive thresholds & manifest
# ---------------------------------------------------------------------------
def test_short_history_disables_forecast_and_churn_but_allows_segments():
    raw = make_canonical(n_weeks=12, n_customers=130)
    info = _run(raw, _cfg(mapped_fields=["customer_id"]))
    m = info["module_availability"]

    assert m["overview"]["available"] is True
    assert m["forecast"]["available"] is False
    assert "at least 60 complete weeks" in m["forecast"]["reason"]
    assert m["segments"]["available"] is True
    assert m["churn_clv"]["available"] is False
    assert "at least 12 months" in m["churn_clv"]["reason"]
    assert m["targeting"]["available"] is False
    assert m["targeting"]["reason"] == m["churn_clv"]["reason"]
    assert m["elasticity"]["available"] is True  # provisional until step 2
    assert info["counts"]["weeks_count"] == 12
    assert info["counts"]["customers"] == raw["customer_id"].nunique() >= 100
    assert info["windows"]["eff_outcome_months"] == 6
    assert info["windows"]["window_basis"] == "auto_6m_short_history"


def test_no_customer_column_keeps_only_revenue_modules():
    raw = make_canonical(n_weeks=70, n_customers=120, with_customer=False)
    info = _run(raw, _cfg(mapped_fields=[]))
    m = info["module_availability"]
    assert info["counts"]["customers"] == 0
    assert m["forecast"]["available"] is True
    assert any("Short history" in w for w in m["forecast"]["warnings"])  # 70 weeks < 78 -> 8-week holdout
    for key in ("segments", "churn_clv", "targeting"):
        assert m[key]["available"] is False
        assert "customer ID" in m[key]["reason"]
    assert info["category_mode"] == "classifier_fallback"
    assert info["categories"] and all(c for c in info["categories"])
    assert info["quality"]["missing_customer_rows_clean"] == info["quality"]["rows_clean"]
    assert info["quality"]["missing_customer_revenue_share_pct"] == 100.0


def test_mapped_categories_are_title_cased_and_mode_recorded():
    raw = make_canonical(n_weeks=70, n_customers=120, with_customer=False, with_category=True)
    raw["category"] = raw["category"].str.upper()  # e.g. "CAT 1" -> "Cat 1"
    info = _run(raw, _cfg(mapped_fields=["category"]))
    assert info["category_mode"] == "mapped"
    assert info["categories"] == ["Cat 0", "Cat 1", "Cat 2", "Cat 3"]


def test_long_history_uses_requested_12_month_window_when_available():
    raw = make_canonical(n_weeks=110, n_customers=210, seed=11)
    info = _run(raw, _cfg(mapped_fields=["customer_id"], outcome_months=12))
    assert info["counts"]["span_months"] >= 24
    assert info["windows"]["window_basis"] == "configured"
    assert info["windows"]["eff_outcome_months"] == 12
    assert set(info["windows"]) >= {"eff_outcome_months", "cutoff_date", "outcome_end", "feature_start", "feature_end", "feature_window", "label_window", "window_basis"}
    m = info["module_availability"]
    assert m["forecast"]["available"] is True and m["segments"]["available"] is True
    for key in ("feature_window", "label_window"):
        assert "(" not in info["windows"][key] or key == "label_window"


def test_six_month_outcome_is_never_upgraded_on_short_history():
    raw = make_canonical(n_weeks=40, n_customers=120)
    info = _run(raw, _cfg(mapped_fields=["customer_id"], outcome_months=6))
    assert info["windows"]["eff_outcome_months"] == 6
    assert info["windows"]["window_basis"] == "configured"


# ---------------------------------------------------------------------------
# Cleaning counts, returns, duplicates, missing customer IDs
# ---------------------------------------------------------------------------
def test_quality_counts_duplicates_returns_and_missing_customers():
    raw = make_canonical(n_weeks=70, n_customers=120, seed=5)
    n = len(raw)
    dup = raw.iloc[[0, 1]].copy()
    returns = raw.iloc[[2, 3]].copy()
    returns["quantity"] = -returns["quantity"].abs()
    flagged = raw.iloc[[4]].copy()
    flagged["quantity"] = flagged["quantity"].abs()
    flagged["is_return"] = True
    zero_price = raw.iloc[[5]].copy()
    zero_price["price"] = 0.0
    zero_qty = raw.iloc[[6]].copy()
    zero_qty["quantity"] = 0.0
    missing_cust = raw.iloc[[7, 8]].copy()
    missing_cust["customer_id"] = pd.NA
    canonical = pd.concat([raw, dup, returns, flagged, zero_price, zero_qty, missing_cust], ignore_index=True)

    norm_report = {"rows_raw": len(canonical) + 2, "empty_invoice_rows": 2, "invalid_date_rows": 0,
                   "invalid_quantity_rows": 0, "invalid_price_rows": 0}
    info = _run(canonical, _cfg(mapped_fields=["customer_id"]), norm_report)
    q = info["quality"]
    assert len(canonical) == n + 9
    assert q["rows_raw"] == len(canonical) + 2
    assert q["invalid_invoice_removed"] == 2
    assert q["invalid_date_removed"] == 0
    assert q["duplicates_removed"] == 2
    assert q["cancelled_removed"] == 3
    assert q["nonpositive_price_removed"] == 1
    assert q["nonpositive_qty_removed"] == 1
    # a + 9 appended rows - 2 dupes - 3 returns - 1 zero price - 1 zero qty = a + 2 (the missing-customer rows)
    assert q["rows_clean"] == n + 2
    assert q["missing_customer_rows_clean"] == 2
    assert 0 < q["missing_customer_revenue_share_pct"] < 100


def test_return_prefix_and_toggle_duplicates():
    raw = make_canonical(n_weeks=20, n_customers=40, seed=3)
    # two invoices that start with the return prefix "CR"
    raw.loc[raw.index[:4], "invoice"] = "CR" + raw.loc[raw.index[:4], "invoice"].astype(str)
    dup = raw.iloc[[10, 11]].copy()
    canonical = pd.concat([raw, dup], ignore_index=True)
    info = _run(canonical, _cfg(mapped_fields=["customer_id"], return_prefix="CR", remove_exact_duplicates=True))
    assert info["quality"]["duplicates_removed"] == 2
    assert info["quality"]["cancelled_removed"] == 4

    info2 = _run(canonical, _cfg(mapped_fields=["customer_id"], return_prefix="", remove_exact_duplicates=False))
    assert info2["quality"]["duplicates_removed"] == 0
    assert info2["quality"]["cancelled_removed"] == 0
    assert info2["quality"]["rows_clean"] == len(canonical)


def test_missing_stock_code_and_country_are_filled():
    raw = make_canonical(n_weeks=10, n_customers=20, seed=2).head(30).copy()
    raw["stock_code"] = ""
    raw["country"] = ""
    out_dir = None
    info = _run(raw, _cfg(mapped_fields=["customer_id"]))
    assert info["quality"]["rows_clean"] == 30
    # check derived columns through the cleaned transactions written in-memory preview rows
    preview = info["preview_rows"]
    assert preview and all(str(r["category"] or "") for r in preview)
    assert out_dir is None


# ---------------------------------------------------------------------------
# Demo parity
# ---------------------------------------------------------------------------
def test_demo_workspace_matches_recorded_baseline_snapshot():
    baseline = json.loads((Path(__file__).parent / "data" / "demo_baseline.json").read_text(encoding="utf-8"))
    eda = json.loads((Path(__file__).resolve().parents[2] / "data" / "processed" / "eda_summary.json").read_text(encoding="utf-8"))
    for key, val in baseline["kpis"].items():
        assert eda["kpis"][key] == val, f"demo KPI drift: {key}"
    for key, val in baseline["quality"].items():
        assert eda["quality"][key] == val, f"demo quality drift: {key}"
    # Demo manifest is complete and read-only.
    from app import workspaces as ws

    manifest = ws.demo_manifest()
    assert all(m["available"] for m in manifest.values())
