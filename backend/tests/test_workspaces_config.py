"""Unit tests for workspace config validation, identifiers, readiness and small helpers."""
from __future__ import annotations

import pytest

import app.exports as exports
import app.jobs as jobs
import app.uploads as uploads
import app.workspaces as ws


# ---------------------------------------------------------------------------
# Config normalisation
# ---------------------------------------------------------------------------
def test_config_defaults_and_currency_symbol_derivation():
    cfg = ws.normalize_config({})
    assert cfg["currency"] == "GBP" and cfg["currency_symbol"] == "£"
    assert cfg["default_margin_pct"] == 35.0
    assert cfg["forecast_horizon_weeks"] == 8
    assert cfg["outcome_months"] == 12
    assert cfg["default_horizon_weeks"] == 4.0
    assert cfg["remove_exact_duplicates"] is True
    assert cfg["return_prefix"] == ""
    assert cfg["category_mode"] == "auto"

    usd = ws.normalize_config({"currency": "usd", "return_prefix": "r", "default_margin_pct": 42.5, "default_horizon_weeks": 12})
    assert usd["currency"] == "USD" and usd["currency_symbol"] == "$"
    assert usd["return_prefix"] == "R"
    assert usd["default_margin_pct"] == 42.5
    assert usd["default_horizon_weeks"] == 12.0
    # currency_symbol is always derived, never accepted from input
    forced = ws.normalize_config({"currency": "EUR", "currency_symbol": "£"})
    assert forced["currency_symbol"] == "€"


@pytest.mark.parametrize(
    "raw, field",
    [
        ({"default_margin_pct": 0.5}, "default_margin_pct"),
        ({"default_margin_pct": 96}, "default_margin_pct"),
        ({"default_margin_pct": "abc"}, "default_margin_pct"),
        ({"forecast_horizon_weeks": 3}, "forecast_horizon_weeks"),
        ({"forecast_horizon_weeks": 13}, "forecast_horizon_weeks"),
        ({"forecast_horizon_weeks": 8.5}, "forecast_horizon_weeks"),
        ({"forecast_horizon_weeks": True}, "forecast_horizon_weeks"),
        ({"outcome_months": 9}, "outcome_months"),
        ({"outcome_months": 24}, "outcome_months"),
        ({"default_horizon_weeks": 0}, "default_horizon_weeks"),
        ({"default_horizon_weeks": 53}, "default_horizon_weeks"),
        ({"return_prefix": "ABCD"}, "return_prefix"),
        ({"return_prefix": "A-1"}, "return_prefix"),
        ({"category_mode": "magic"}, "category_mode"),
        ({"remove_exact_duplicates": "yes"}, "remove_exact_duplicates"),
        ({"currency": "XYZ"}, "currency"),
        ({"unknown_setting": 1}, "unknown_setting"),
    ],
)
def test_config_rejects_out_of_range_values_with_field_errors(raw, field):
    with pytest.raises(ws.ConfigValidationError) as exc:
        ws.normalize_config(raw)
    assert field in exc.value.extra["errors"]
    assert exc.value.status_code == 400


def test_config_accepts_boundary_values():
    cfg = ws.normalize_config({
        "default_margin_pct": 95, "forecast_horizon_weeks": 12, "outcome_months": 6,
        "default_horizon_weeks": 52, "return_prefix": "CR", "category_mode": "classifier",
    })
    assert cfg["default_margin_pct"] == 95.0 and cfg["forecast_horizon_weeks"] == 12
    assert cfg["outcome_months"] == 6 and cfg["default_horizon_weeks"] == 52.0
    assert ws.normalize_config({"default_margin_pct": 1, "forecast_horizon_weeks": 4, "default_horizon_weeks": 1})["default_margin_pct"] == 1.0


def test_config_merges_into_base_and_tracks_rerun_need():
    base = ws.normalize_config({"currency": "USD", "forecast_horizon_weeks": 8, "category_mode": "mapped"})
    merged = ws.normalize_config({"default_margin_pct": 50}, base=base)
    assert merged["currency"] == "USD" and merged["category_mode"] == "mapped"
    assert merged["default_margin_pct"] == 50.0

    meta = {
        "kind": "uploaded", "active_version": "v1",
        "config": merged, "trained_config": ws.training_config(merged),
    }
    assert ws.needs_rerun(meta) is False
    # Display/simulator defaults do not require retraining.
    meta["config"] = ws.normalize_config({"default_margin_pct": 60, "default_horizon_weeks": 9}, base=merged)
    assert ws.needs_rerun(meta) is False
    # Training-affecting settings do.
    meta["config"] = ws.normalize_config({"forecast_horizon_weeks": 12}, base=merged)
    assert ws.needs_rerun(meta) is True
    # Demo and never-trained workspaces never report needs_rerun.
    assert ws.needs_rerun({**meta, "kind": "demo"}) is False
    assert ws.needs_rerun({**meta, "active_version": None}) is False


# ---------------------------------------------------------------------------
# Identifiers, names, filenames
# ---------------------------------------------------------------------------
def test_ids_and_path_safety():
    assert ws.is_valid_workspace_id("ws_ab12cd34ef")
    assert not ws.is_valid_workspace_id("ws_short")
    assert not ws.is_valid_workspace_id("../etc")
    assert not ws.is_valid_workspace_id("ws_AB12CD34EF")
    assert ws.new_workspace_id().startswith("ws_") and ws.is_valid_workspace_id(ws.new_workspace_id())
    assert uploads.new_upload_id().startswith("up_")

    with pytest.raises(ws.WorkspaceNotFound):
        ws.workspace_dir("..\\..\\windows")
    with pytest.raises(ws.WorkspaceNotFound):
        ws.workspace_dir("demo")
    assert ws.workspace_dir("ws_ab12cd34ef").parent == ws.WORKSPACES_ROOT.resolve()

    with pytest.raises(ws.WorkspaceNotFound):
        ws.staging_dir("..")
    assert jobs.job_path("ws_ab12cd34ef", "job_abc123").name == "job_abc123.json"
    with pytest.raises(ws.WorkspaceNotFound):
        jobs.job_path("ws_ab12cd34ef", "../job_abc")
    with pytest.raises(ws.WorkspaceNotFound):
        jobs.job_path("ws_ab12cd34ef", "evil")


def test_clean_workspace_name_and_safe_filename():
    cleaned = uploads.clean_workspace_name("  My <b>Shop</b>  ")
    assert "<" not in cleaned and ">" not in cleaned and "  " not in cleaned
    assert cleaned.startswith("My") and "Shop" in cleaned
    assert uploads.clean_workspace_name("   ") == "My workspace"
    assert uploads.clean_workspace_name(None, fallback="Fallback") == "Fallback"
    assert len(uploads.clean_workspace_name("x" * 100)) == 60
    assert uploads.safe_filename("C:\\Users\\me\\Orders 2024.csv") == "Orders 2024.csv"
    assert uploads.safe_filename("../../evil?.csv") == "evil_.csv"
    assert uploads.safe_filename("") == "upload"
    assert exports.slugify("Northside Grocer (synthetic)") == "northside-grocer-synthetic"
    assert exports.slugify("!!!") == "workspace"


# ---------------------------------------------------------------------------
# Demo workspace + readiness helpers
# ---------------------------------------------------------------------------
def test_demo_workspace_is_readonly_and_has_all_core_modules():
    d = ws.load_workspace("demo")
    assert d["kind"] == "demo" and d["readonly"] is True and d["active_version"] == "demo"
    summary = ws.workspace_summary(d)
    assert summary["modules_summary"] == {
        "overview": True, "forecast": True, "segments": True, "churn_clv": True,
        "elasticity": True, "targeting": True, "insights": True, "assistant": True,
    }
    assert d["config"]["return_prefix"] == "C"
    with pytest.raises(ws.WorkspaceReadonly) as exc:
        ws.save_workspace(d)
    assert exc.value.status_code == 403
    with pytest.raises(ws.WorkspaceReadonly):
        ws.delete_workspace_files("demo")


def test_readiness_state_and_warnings():
    ok = {k: {"available": True, "reason": None, "warnings": []} for k in
          ("overview", "forecast", "segments", "churn_clv", "elasticity", "targeting", "insights", "assistant")}
    assert ws.compute_ready_state(ok) == "ready"
    assert ws.manifest_warnings(ok) == []
    assert ws.modules_summary(ok)["forecast"] is True

    warned = {**ok, "churn_clv": {"available": True, "reason": None, "warnings": ["6-month outcome window"], "low_confidence": False}}
    assert ws.compute_ready_state(warned) == "ready_with_warnings"
    mw = ws.manifest_warnings(warned)
    assert len(mw) == 1 and "6-month outcome window" in mw[0] and "Churn" in mw[0]

    partial = {**ok, "segments": {"available": False, "reason": "Needs 100 customers.", "warnings": [], "low_confidence": False}}
    assert ws.compute_ready_state(partial) == "ready_with_warnings"
    assert ws.modules_summary(partial)["segments"] is False
    assert ws.compute_ready_state({}) == "ready_with_warnings"  # missing entries count as unavailable


def test_require_module_error_contract():
    # demo supports every module; unknown ids raise 404
    ctx = ws.require_module("demo", "forecast")
    assert ctx.workspace_id == "demo" and ctx.version == "demo"
    with pytest.raises(ws.WorkspaceNotFound) as exc:
        ws.require_module("ws_0000000000", "forecast")
    assert exc.value.status_code == 404
