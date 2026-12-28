"""Synthetic sample tests: deterministic generators, preset mapping/config validity, fast prepare runs."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

import normalize as nz
from common import PipelineConfig
from samples import build_sample, get_sample, list_samples
from samples.generate import SAMPLE_PRESETS

_PIPELINE = Path(__file__).resolve().parents[1] / "pipeline"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, _PIPELINE / filename)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


prepare_mod = _load("rp_prepare_samples_test", "01_prepare_data.py")

EXPECTED_IDS = ["grocery-growth", "fashion-dtc", "kiosk-no-customers"]


def test_sample_catalog_metadata(client):
    r = client.get("/api/samples")
    assert r.status_code == 200
    items = r.json()["items"]
    assert [s["id"] for s in items] == EXPECTED_IDS
    by_id = {s["id"]: s for s in items}
    assert by_id["grocery-growth"]["currency"] == "GBP" and by_id["grocery-growth"]["customers"] == 420
    assert by_id["fashion-dtc"]["currency"] == "USD" and by_id["fashion-dtc"]["weeks"] == 86
    assert by_id["kiosk-no-customers"]["includes_customer_id"] is False and by_id["kiosk-no-customers"]["customers"] == 0
    for s in items:
        assert s["rows"] > 2000 and s["weeks"] > 60 and s["categories"]
        assert s["preset_mapping"]["invoice"] and s["preset_mapping"]["price"]
        assert "customer_id" not in s["preset_mapping"] or s["id"] != "kiosk-no-customers"
        assert s["preset_config"]["currency"] == s["currency"]
        assert s["highlights"] and s["description"]
    assert client.get("/api/samples/grocery-growth").json()["id"] == "grocery-growth"


@pytest.mark.parametrize("sample_id", EXPECTED_IDS)
def test_samples_are_deterministic_and_clean(sample_id):
    a = build_sample(sample_id)
    b = build_sample(sample_id)
    assert a.equals(b)
    spec = SAMPLE_PRESETS[sample_id]
    assert len(a) == len(b) and len(a) > 1000
    for col in ("order_id", "order_date", "product_name", "sku", "category", "units", "unit_price", "country", "is_return"):
        assert col in a.columns
    assert not a["order_id"].isna().any() and not a["order_date"].isna().any()
    assert (a["units"] != 0).all() and (a["unit_price"] > 0).all() and (a["units"] < 0).any()
    # Realistic messiness: some returns, duplicate lines and (except the anonymous kiosk) missing customers.
    assert a["is_return"].any()
    assert a.duplicated().any()
    cid = a["customer_id"].astype("string").fillna("").str.strip()
    if spec["has_customers"]:
        assert (cid != "").any() and (cid == "").any()  # some guest/anonymous baskets
    else:
        assert (cid == "").all()

    sample = get_sample(sample_id)
    _, errors, _ = nz.validate_mapping(sample["mapping"], list(a.columns))
    assert errors == {}
    canonical, report = nz.normalize_frame(a, sample["mapping"], {"date_format": "auto"})
    assert len(canonical) == len(a) and report["rows_valid"] == len(a)
    assert report["invalid_date_rows"] == 0 and report["invalid_quantity_rows"] == 0 and report["invalid_price_rows"] == 0
    assert report["price_source"] == "unit_price"
    assert report["customer_id_mode"] == ("numeric" if spec["has_customers"] else "none")


@pytest.mark.parametrize("sample_id", EXPECTED_IDS)
def test_sample_presets_prepare_expected_modules(sample_id):
    spec = SAMPLE_PRESETS[sample_id]
    sample = get_sample(sample_id)
    raw = build_sample(sample_id)
    canonical, report = nz.normalize_frame(raw, sample["mapping"], {"date_format": "auto"})
    cfg = PipelineConfig.from_meta({
        "kind": "sample", "name": spec["name"], "source": {"dataset_label": spec["dataset_label"]},
        "config": {**spec["config"], "currency_symbol": spec["currency_symbol"]},
        "mapping": sample["mapping"],
    })
    assert cfg.is_demo is False
    info = prepare_mod.prepare_data(canonical, cfg, None, norm_report=report, preview_only=True)
    counts, windows, m = info["counts"], info["windows"], info["module_availability"]

    if sample_id == "grocery-growth":
        assert counts["weeks_count"] == 114 and counts["customers"] >= 380
        assert windows["eff_outcome_months"] == 12 and windows["window_basis"] == "configured"
        assert all(m[k]["available"] for k in m)
        assert not any(v["warnings"] for v in m.values()) and not any(m[k].get("low_confidence") for k in m)
        assert info["category_mode"] == "mapped"
        assert sorted(info["categories"]) == ["Bakery", "Beverages", "Dairy & Eggs", "Fresh Produce", "Pantry"]
        assert info["quality"]["duplicates_removed"] > 0 and info["quality"]["cancelled_removed"] > 0
        assert 0 < info["quality"]["missing_customer_revenue_share_pct"] < 10
    elif sample_id == "fashion-dtc":
        assert counts["weeks_count"] >= 80 and counts["customers"] >= 290
        assert windows["eff_outcome_months"] == 6 and windows["window_basis"] == "auto_6m_short_history"
        assert all(m[k]["available"] for k in m)
        assert not m["forecast"]["warnings"]  # 86 weeks is long enough for the 12-week holdout
        assert any("6-month outcome window" in w for w in m["churn_clv"]["warnings"])
        assert sorted(info["categories"]) == ["Accessories", "Bottoms", "Outerwear", "Tops"]
    else:  # kiosk-no-customers
        assert counts["customers"] == 0 and counts["weeks_count"] == 72
        assert m["overview"]["available"] and m["forecast"]["available"] and m["elasticity"]["available"]
        for key in ("segments", "churn_clv", "targeting"):
            assert m[key]["available"] is False and "customer ID" in m[key]["reason"]
        assert any("Short history" in w for w in m["forecast"]["warnings"])  # 72 weeks < 78
        assert info["quality"]["missing_customer_rows_clean"] == info["quality"]["rows_clean"]
        assert info["quality"]["missing_customer_revenue_share_pct"] == 100.0
        assert sorted(info["categories"]) == ["Food & Snacks", "Hot Drinks"]
