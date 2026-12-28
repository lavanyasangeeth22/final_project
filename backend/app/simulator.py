from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


# ===========================================================================
# PRICING SIMULATOR
# ===========================================================================
def _category_economics(base_weekly: float, elasticity: float, discount_pct: float, margin_pct: float, weeks: float) -> dict[str, float]:
    """Simulate one category.

    Base price = 1, base units = base_weekly / 1, so base weekly revenue = base_weekly.
    Price multiplier m = 1 - discount/100. Units scale by m^elasticity (elasticity < 0).
    Unit cost = 1 - margin. Profit = revenue - unit_cost * units.
    """
    m = 1.0 - discount_pct / 100.0
    if m <= 0.05:
        m = 0.05
    base = base_weekly * weeks
    units_mult = float(m ** elasticity)
    new_rev = base * m * units_mult
    base_cost = base * (1.0 - margin_pct / 100.0)
    new_cost = base_cost * units_mult
    base_profit = base * margin_pct / 100.0
    new_profit = new_rev - new_cost
    return {
        "base_revenue": round(base, 2),
        "new_revenue": round(new_rev, 2),
        "revenue_delta": round(new_rev - base, 2),
        "revenue_delta_pct": round((new_rev / base - 1.0) * 100.0, 2) if base else 0.0,
        "price_multiplier": round(m, 4),
        "units_multiplier": round(units_mult, 4),
        "units_delta_pct": round((units_mult - 1.0) * 100.0, 2),
        "base_profit": round(base_profit, 2),
        "new_profit": round(new_profit, 2),
        "profit_delta": round(new_profit - base_profit, 2),
        "profit_delta_pct": round((new_profit / base_profit - 1.0) * 100.0, 2) if base_profit else 0.0,
        "margin_after_discount_pct": round(
            ((m - (1.0 - margin_pct / 100.0)) / m) * 100.0, 2
        ) if m > 0 else 0.0,
    }


def _best_price_move(elasticity: float, margin_pct: float, grid: np.ndarray) -> tuple[float, float]:
    """Return (best_price_change_pct, profit_index) maximizing profit multiplier vs base.

    price_change_pct > 0 is a price increase, < 0 is a discount. Search is capped at
    +25% / -50% because constant-elasticity extrapolation beyond that is not credible.
    """
    best_pc, best_idx = 0.0, 1.0
    c = 1.0 - margin_pct / 100.0
    for pc in grid:
        m = max(1.0 + pc / 100.0, 0.05)
        units_mult = float(m ** elasticity)
        idx = units_mult * (m - c) / (margin_pct / 100.0)
        if idx > best_idx:
            best_idx, best_pc = idx, float(pc)
    return best_pc, best_idx


def run_pricing_simulation(elasticity_artifact: dict[str, Any], discounts: dict[str, float], margin_pct: float, weeks: float) -> dict[str, Any]:
    base_map: dict[str, float] = elasticity_artifact["base_weekly_revenue_last4w"]
    rows = []
    total = {
        "base_revenue": 0.0, "new_revenue": 0.0, "revenue_delta": 0.0,
        "base_profit": 0.0, "new_profit": 0.0, "profit_delta": 0.0,
    }
    base_units_rev = 0.0
    new_units_equiv = 0.0
    grid = np.arange(-50.0, 25.01, 1.0)  # price change %: +25% increase .. -50% discount

    opt_rows = []
    for c in elasticity_artifact["by_category"]:
        cat = c["category"]
        if cat not in base_map:
            continue
        d = float(discounts.get(cat, 0.0))
        # discounts: 0..50 = price cut; negative (-25..0) = price increase
        d = min(max(d, -25.0), 50.0)
        res = _category_economics(base_map[cat], c["elasticity"], d, margin_pct, weeks)
        row = {
            "category": cat,
            "elasticity": c["elasticity"],
            "elasticity_confidence": c["confidence"],
            "discount_pct": round(d, 1),
            **res,
        }
        rows.append(row)
        for k in total:
            total[k] += res[k]
        base_units_rev += res["base_revenue"]
        new_units_equiv += res["base_revenue"] * res["units_multiplier"]

        best_pc, _ = _best_price_move(c["elasticity"], margin_pct, grid)
        best_disc = max(0.0, -best_pc)
        best_res = _category_economics(base_map[cat], c["elasticity"], best_disc, margin_pct, weeks)
        if best_pc > 0:
            # price increase: re-run economics with negative "discount"
            best_res = _category_economics(base_map[cat], c["elasticity"], -best_pc, margin_pct, weeks)
        opt_rows.append({
            "category": cat,
            "elasticity": c["elasticity"],
            "recommended_price_change_pct": round(best_pc, 1),
            "action": "raise price" if best_pc > 0.05 else ("discount" if best_pc < -0.05 else "hold price"),
            "profit_delta": round(best_res["new_profit"] - best_res["base_profit"], 2),
            "profit_delta_pct": best_res["profit_delta_pct"],
            "revenue_delta_pct": best_res["revenue_delta_pct"],
            "units_delta_pct": best_res["units_delta_pct"],
        })

    rows.sort(key=lambda r: r["base_revenue"], reverse=True)
    total_out = {
        "base_revenue": round(total["base_revenue"], 2),
        "new_revenue": round(total["new_revenue"], 2),
        "revenue_delta": round(total["revenue_delta"], 2),
        "revenue_delta_pct": round((total["new_revenue"] / total["base_revenue"] - 1.0) * 100.0, 2) if total["base_revenue"] else 0.0,
        "base_profit": round(total["base_profit"], 2),
        "new_profit": round(total["new_profit"], 2),
        "profit_delta": round(total["profit_delta"], 2),
        "profit_delta_pct": round((total["new_profit"] / total["base_profit"] - 1.0) * 100.0, 2) if total["base_profit"] else 0.0,
        "units_delta_pct": round((new_units_equiv / base_units_rev - 1.0) * 100.0, 2) if base_units_rev else 0.0,
    }

    # Uniform-discount curve for the chart (0..50% in 5% steps, same cap as the discount policy)
    curve = []
    for d in np.arange(0, 55, 5.0):
        b_rev = n_rev = b_prof = n_prof = 0.0
        for c in elasticity_artifact["by_category"]:
            cat = c["category"]
            if cat not in base_map:
                continue
            r = _category_economics(base_map[cat], c["elasticity"], float(d), margin_pct, weeks)
            b_rev += r["base_revenue"]
            n_rev += r["new_revenue"]
            b_prof += r["base_profit"]
            n_prof += r["new_profit"]
        curve.append({
            "discount_pct": float(d),
            "revenue": round(n_rev, 2),
            "profit": round(n_prof, 2),
            "revenue_delta_pct": round((n_rev / b_rev - 1.0) * 100.0, 2) if b_rev else 0.0,
            "profit_delta_pct": round((n_prof / b_prof - 1.0) * 100.0, 2) if b_prof else 0.0,
        })

    total_base_profit = total_out["base_profit"]
    total_opt_profit = sum(r["profit_delta"] for r in opt_rows) + total_base_profit
    opt_rows.sort(key=lambda r: r["profit_delta"], reverse=True)
    optimal = {
        "per_category": opt_rows,
        "base_total_profit": round(total_base_profit, 2),
        "optimal_total_profit": round(total_opt_profit, 2),
        "profit_uplift": round(total_opt_profit - total_base_profit, 2),
        "profit_uplift_pct": round((total_opt_profit / total_base_profit - 1.0) * 100.0, 2) if total_base_profit else 0.0,
        "search_range": "price change from -50% (discount) to +25% (increase), 1% steps",
    }

    n_obs = (elasticity_artifact.get("overall") or {}).get("n_obs")
    if isinstance(n_obs, (int, float)) and n_obs > 0:
        obs_label = f"{n_obs / 1000:.0f}k" if n_obs >= 1000 else f"{int(n_obs)}"
    else:
        obs_label = "the available"
    return {
        "inputs": {"margin_pct": margin_pct, "horizon_weeks": weeks, "discounts": discounts},
        "total": total_out,
        "by_category": rows,
        "uniform_curve": curve,
        "optimal": optimal,
        "note": (
            "Simulation uses constant category-level elasticities from a within-item fixed-effects model "
            f"on {obs_label} item-weeks. Profit assumes constant unit cost = 1 - margin. With |elasticity| > 1, "
            "discounts grow revenue but usually cut profit at normal margins; the optimizer therefore "
            "searches both price increases (capped at +25%) and discounts (capped at -50%), and ignores "
            "competitive and cross-category effects."
        ),
    }


# ===========================================================================
# TARGETING SIMULATOR
# ===========================================================================
def run_targeting_simulation(scores: pd.DataFrame, seg_meta: dict[str, dict], req: dict[str, Any]) -> dict[str, Any]:
    s = scores.copy()
    eligible = s
    if req["segments"]:
        eligible = eligible.loc[eligible["segment"].isin(req["segments"])]
    if req["risk_bands"]:
        eligible = eligible.loc[eligible["risk_band"].isin(req["risk_bands"])]
    eligible = eligible.loc[eligible["churn_prob"] >= req["min_churn"]]
    eligible = eligible.loc[eligible["churn_prob"] < 1.0]  # fully churned customers have no active spend to save

    eligible = eligible.sort_values("clv_pred", ascending=False)
    available = int(len(eligible))
    if req.get("max_customers"):
        target = eligible.head(int(req["max_customers"]))
    else:
        target = eligible
    n_target = int(len(target))

    margin = req["margin_pct"] / 100.0
    lift = req["retention_lift_pct"] / 100.0
    offer = req["offer_discount_pct"] / 100.0
    contact_cost = req["contact_cost"]

    def economics(df: pd.DataFrame) -> dict[str, Any]:
        n = int(len(df))
        if n == 0:
            return {
                "customers": 0, "avg_churn_prob": 0.0, "avg_clv": 0.0, "historic_revenue": 0.0,
                "expected_incremental_revenue": 0.0, "expected_incremental_units_equiv": 0.0,
                "gross_margin": 0.0, "discount_cost": 0.0, "contact_cost_total": 0.0,
                "net_incremental_profit": 0.0, "roi_pct": 0.0, "cost_per_retained_pound": 0.0,
            }
        # CLV already includes P(active). Recovering `lift` of at-risk value ~= lift * CLV_pred.
        inc_rev = float((df["clv_pred"] * lift).sum())
        gross = inc_rev * margin
        disc = inc_rev * offer
        contacts = n * contact_cost
        net = gross - disc - contacts
        invested = disc + contacts
        return {
            "customers": n,
            "avg_churn_prob": round(float(df["churn_prob"].mean()), 4),
            "avg_clv": round(float(df["clv_pred"].mean()), 2),
            "historic_revenue": round(float(df["monetary"].sum()), 2),
            "expected_incremental_revenue": round(inc_rev, 2),
            "gross_margin": round(gross, 2),
            "discount_cost": round(disc, 2),
            "contact_cost_total": round(contacts, 2),
            "net_incremental_profit": round(net, 2),
            "roi_pct": round(net / invested * 100.0, 1) if invested > 0 else 0.0,
        }

    targeted = economics(target)
    # No-targeting alternative: contact everyone eligible (same economics, no ranking cap)
    eligible_econ = economics(eligible) if req.get("max_customers") else dict(targeted)

    by_segment = []
    for seg_name, g in target.groupby("segment"):
        e = economics(g)
        base = e["customers"]
        by_segment.append({
            "segment": seg_name,
            "share_pct": round(base / n_target * 100.0, 1) if n_target else 0.0,
            "color": seg_meta.get(seg_name, {}).get("color", "#64748b"),
            **e,
        })
    by_segment.sort(key=lambda r: r["net_incremental_profit"], reverse=True)

    # Sensitivity: net profit across retention lift assumptions (5%..40%)
    sensitivity = []
    for lp in (5.0, 10.0, 15.0, 20.0, 30.0, 40.0):
        inc = float((target["clv_pred"] * (lp / 100.0)).sum())
        net = inc * margin - inc * offer - n_target * contact_cost
        sensitivity.append({
            "retention_lift_pct": lp,
            "net_incremental_profit": round(net, 2),
            "roi_pct": round(net / (inc * offer + n_target * contact_cost) * 100.0, 1) if (inc * offer + n_target * contact_cost) > 0 else 0.0,
        })

    return {
        "assumptions": {
            "model": "Incremental revenue = retention_lift_pct x CLV predicted (CLV already probability-weighted by churn). Campaign cost = discount on incremental revenue + contact cost per targeted customer.",
            "segments": req["segments"] or ["All"],
            "risk_bands": req["risk_bands"] or ["All"],
            "min_churn": req["min_churn"],
            "max_customers": req.get("max_customers"),
            "retention_lift_pct": req["retention_lift_pct"],
            "offer_discount_pct": req["offer_discount_pct"],
            "contact_cost": contact_cost,
            "margin_pct": req["margin_pct"],
        },
        "eligible_customers": available,
        "targeted": targeted,
        "eligible_all": eligible_econ,
        "by_segment": by_segment,
        "sensitivity": sensitivity,
    }
