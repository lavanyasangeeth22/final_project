"""Smoke test the RetailPulse API against a running server (default http://127.0.0.1:8000).

Usage: .venv\\Scripts\\python.exe backend\\smoke_test.py
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
FAILURES: list[str] = []


def get(path: str):
    try:
        with urllib.request.urlopen(BASE + path) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def post(path: str, body: dict):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + (f" | {detail}" if detail else ""))
    if not cond:
        FAILURES.append(name)


# ---- GET endpoints ----
for path, keys in [
    ("/api/health", ["status", "artifacts"]),
    ("/api/overview", ["kpis", "monthly", "revenue_by_category", "weekly_revenue"]),
    ("/api/forecast", ["series", "comparison", "best_model", "categories"]),
    ("/api/segments", ["segments", "k", "silhouette", "points"]),
    ("/api/churn-clv", ["churn", "clv", "top_risk", "priority_winback_targets"]),
    ("/api/elasticity", ["overall", "by_category", "base_weekly_revenue_last4w"]),
    ("/api/insights", ["forecast", "segmentation", "churn", "clv", "elasticity", "data"]),
    ("/api/customers/filters", ["segments", "risk_bands", "countries"]),
    ("/api/customers?limit=5&sort=clv_pred&order=desc", ["items", "total"]),
    ("/api/customers?segment=Champions&limit=3", ["items"]),
    ("/api/customers/12347", ["customer_id", "segment", "churn_prob", "clv_pred"]),
]:
    st, d = get(path)
    ok = st == 200 and all(k in d for k in keys)
    check(f"GET {path}", ok, f"status={st}")

st, d = get("/api/forecast?series=Toys%20%26%20Games")
check("GET /api/forecast?series=...", st == 200 and "Toys & Games" in d.get("series", {}), f"status={st}")
st, _ = get("/api/customers?sort=bogus")
check("GET /api/customers bad sort -> 400", st == 400, f"status={st}")
st, _ = get("/api/customers/99999999")
check("GET /api/customers unknown -> 404", st == 404, f"status={st}")

# ---- Pricing simulator ----
st, d = post("/api/simulate/pricing", {
    "discounts": {"Kitchen & Dining": 10, "Home Decor": 15}, "margin_pct": 35, "horizon_weeks": 4,
})
check("POST pricing", st == 200 and "total" in d and len(d.get("by_category", [])) == 11, f"status={st}")
if st == 200:
    t = d["total"]
    print(f"     total: revenue {t['revenue_delta_pct']:+.2f}%  profit {t['profit_delta_pct']:+.2f}%  units {t['units_delta_pct']:+.2f}%")
    o = d["optimal"]
    print(f"     optimal profit uplift {o['profit_uplift_pct']:+.2f}%  ({o['base_total_profit']:,.0f} -> {o['optimal_total_profit']:,.0f})")
    for r in o["per_category"][:11]:
        print("       {:24s} {:11s} {:+5.1f}%  profit {:+6.1f}%  rev {:+6.1f}%".format(
            r["category"], r["action"], r["recommended_price_change_pct"],
            r["profit_delta_pct"], r["revenue_delta_pct"]))
    check("pricing discounts hurt profit at 35% margin", t["profit_delta"] < 0)
    check("pricing optimal uplift positive", o["profit_uplift"] > 0)
    check("pricing categories complete", len(d["by_category"]) == 11 and len(d["uniform_curve"]) == 11)

st, d = post("/api/simulate/pricing", {
    "discounts": {"Kitchen & Dining": -10, "Home Decor": 0}, "margin_pct": 35, "horizon_weeks": 4,
})
check("POST pricing negative discount = price increase", st == 200 and d["total"]["new_revenue"] != d["total"]["base_revenue"] and d["total"]["profit_delta"] > 0, f"status={st} delta={d.get('total', {}).get('profit_delta_pct') if st == 200 else None}")

st, d = post("/api/simulate/pricing", {"discounts": {"Nope": 5}})
check("POST pricing unknown category -> 400", st == 400, f"status={st}")

# ---- Targeting simulator ----
st, d = post("/api/simulate/targeting", {
    "segments": ["At Risk", "Champions"], "min_churn": 0.5, "max_customers": 1000,
    "retention_lift_pct": 15, "offer_discount_pct": 10, "contact_cost": 0.75, "margin_pct": 35,
})
check("POST targeting", st == 200 and d.get("eligible_customers", 0) > 0 and len(d.get("by_segment", [])) > 0, f"status={st}")
if st == 200:
    t = d["targeted"]
    print("     targeted: {} customers | incr revenue £{:,.0f} | net profit £{:,.0f} | ROI {:.1f}%".format(
        t["customers"], t["expected_incremental_revenue"], t["net_incremental_profit"], t["roi_pct"]))
    for r in d["by_segment"]:
        print("       {:18s} n={:4d}  avg churn {:.2f}  incr rev £{:>9,.0f}  net £{:>7,.0f}".format(
            r["segment"], r["customers"], r["avg_churn_prob"], r["expected_incremental_revenue"], r["net_incremental_profit"]))
    check("targeting for guidance", t["expected_incremental_revenue"] >= 0)

st, d = post("/api/simulate/targeting", {"risk_bands": ["High", "Critical"], "min_churn": 0.6, "retention_lift_pct": 20})
check("POST targeting risk bands", st == 200 and d["targeted"]["customers"] > 0, f"status={st}")

st, _ = post("/api/simulate/targeting", {"segments": ["NotASegment"]})
check("POST targeting unknown segment -> 400", st == 400, f"status={st}")

print()
if FAILURES:
    print(f"{len(FAILURES)} FAILED: {FAILURES}")
    sys.exit(1)
print("All smoke tests passed.")
