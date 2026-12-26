"""RetailPulse - Step 4: model training pipeline.

Trains and saves:
  backend/artifacts/forecast.json        weekly revenue forecast (LightGBM, XGBoost, baselines, CI)
  backend/artifacts/segments.json        K-Means customer segmentation on RFM
  backend/artifacts/churn_clv.json       churn classifier + CLV regressor metrics & insights
  backend/artifacts/elasticity.json      price elasticity per category (item fixed-effects)
  backend/artifacts/customer_scores.parquet  per-customer segment + churn_prob + clv_pred

Run: .venv\\Scripts\\python.exe backend\\pipeline\\02_train_models.py
"""
from __future__ import annotations

import json
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier, LGBMRegressor
from sklearn.cluster import KMeans
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
    roc_auc_score,
    silhouette_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier, XGBRegressor

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "processed"
ART = ROOT / "backend" / "artifacts"
ART.mkdir(parents=True, exist_ok=True)
RNG = 42


def dump(obj, path: Path) -> None:
    def _conv(o):
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return round(float(o), 6)
        if isinstance(o, (np.bool_,)):
            return bool(o)
        if isinstance(o, pd.Timestamp):
            return o.strftime("%Y-%m-%d")
        return str(o)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, default=_conv)
    print(f"  wrote {path.relative_to(ROOT)} ({path.stat().st_size / 1024:.1f} KB)")


def reg_metrics(y_true, y_pred) -> dict:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    wmape = float(np.sum(np.abs(y_true - y_pred)) / max(np.sum(np.abs(y_true)), 1e-9) * 100)
    return {
        "wmape": round(wmape, 2),
        "mae": round(float(mean_absolute_error(y_true, y_pred)), 2),
        "rmse": round(float(np.sqrt(mean_squared_error(y_true, y_pred))), 2),
    }


# ===========================================================================
# 1) DEMAND FORECASTING  (direct multi-horizon, pooled across series)
# ===========================================================================
def build_forecast() -> None:
    print("\n[1/5] Forecast model ...")
    weekly = pd.read_parquet(OUT / "weekly_category.parquet")
    weekly["week_start"] = pd.to_datetime(weekly["week_start"])
    cats = sorted(weekly["category"].unique())
    all_weeks = pd.date_range(weekly["week_start"].min(), weekly["week_start"].max(), freq="7D")
    piv = (
        weekly.pivot_table(index="week_start", columns="category", values="revenue", aggfunc="sum")
        .reindex(all_weeks)
        .fillna(0.0)
    )
    piv["Total"] = piv.sum(axis=1)
    series_names = ["Total"] + cats
    y_mat = piv[series_names].to_numpy(dtype=float).T   # shape: (n_series, n_weeks)
    dates = list(piv.index)
    n_weeks = len(dates)
    cat_code = {s: i for i, s in enumerate(series_names)}
    cat_dtype = pd.CategoricalDtype(categories=list(range(len(series_names))))

    def days_to_xmas(d: pd.Timestamp) -> int:
        xmas = pd.Timestamp(year=d.year, month=12, day=25)
        if d > xmas:
            xmas = pd.Timestamp(year=d.year + 1, month=12, day=25)
        return int((xmas - d).days)

    def make_row(si: int, t: int, h: int) -> dict:
        y = y_mat[si]
        last = lambda k: float(y[t - k + 1]) if t - k + 1 >= 0 else np.nan
        target = dates[t + h] if t + h < len(dates) else dates[t] + pd.Timedelta(days=7 * h)
        woy = int(target.isocalendar().week)
        win13 = y[max(0, t - 12): t + 1]
        win8 = y[max(0, t - 7): t + 1]
        win4 = y[max(0, t - 3): t + 1]

        def at(idx: int) -> float:
            return float(y[idx]) if 0 <= idx < len(y) else np.nan

        seasonal_naive = at(t + h - 52)
        return {
            "lag_1": last(1), "lag_2": last(2), "lag_3": last(3), "lag_4": last(4),
            "lag_8": last(8), "lag_52": last(52),
            "seasonal_naive": seasonal_naive,
            "roll_mean_4": float(np.mean(win4)), "roll_mean_8": float(np.mean(win8)),
            "roll_mean_13": float(np.mean(win13)) if t >= 12 else np.nan,
            "roll_std_4": float(np.std(win4)), "roll_std_8": float(np.std(win8)),
            "roll_min_4": float(np.min(win4)), "roll_max_4": float(np.max(win4)),
            "horizon": h,
            "category_code": cat_code[series_names[si]],
            "week_of_year": woy,
            "month": int(target.month),
            "quarter": int(target.quarter),
            "sin_woy": float(np.sin(2 * np.pi * woy / 52.18)),
            "cos_woy": float(np.cos(2 * np.pi * woy / 52.18)),
            "days_to_xmas": days_to_xmas(target),
            "is_holiday_season": int(target.month in (11, 12)),
        }

    FEATS = [
        "lag_1", "lag_2", "lag_3", "lag_4", "lag_8", "lag_52",
        "roll_mean_4", "roll_mean_8", "roll_mean_13", "roll_std_4", "roll_std_8",
        "roll_min_4", "roll_max_4", "horizon", "category_code",
        "week_of_year", "month", "quarter", "sin_woy", "cos_woy",
        "days_to_xmas", "is_holiday_season",
        "seasonal_naive",
    ]
    CAT_FEATS = ["category_code"]
    READABLE = {
        "lag_1": "Last week revenue", "lag_2": "2 weeks ago", "lag_3": "3 weeks ago",
        "lag_4": "4 weeks ago", "lag_8": "8 weeks ago", "lag_52": "52 weeks ago",
        "seasonal_naive": "Same week last year",
        "roll_mean_4": "4-week rolling mean", "roll_mean_8": "8-week rolling mean",
        "roll_mean_13": "13-week rolling mean", "roll_std_4": "4-week volatility",
        "roll_std_8": "8-week volatility", "roll_min_4": "4-week min",
        "roll_max_4": "4-week max", "horizon": "Forecast horizon",
        "category_code": "Product category", "week_of_year": "Week of year",
        "month": "Month", "quarter": "Quarter", "sin_woy": "Seasonality (sin)",
        "cos_woy": "Seasonality (cos)", "days_to_xmas": "Days to Christmas",
        "is_holiday_season": "Nov/Dec holiday season",
    }

    def make_frame(origins, horizons, max_target: int) -> pd.DataFrame:
        rows, idx = [], []
        for si in range(len(series_names)):
            for t in origins:
                for h in horizons:
                    if t + h > max_target:
                        continue
                    rows.append(make_row(si, t, h))
                    idx.append((si, t, h))
        X = pd.DataFrame(rows, columns=FEATS)
        X["category_code"] = X["category_code"].astype(cat_dtype)
        return X, idx

    EVAL_ORIGIN = n_weeks - 13          # 89 for 102 weeks -> holdout = weeks 90..101 (12 weeks)
    H = 12
    FUTURE_H = 8

    # --- evaluation model: never sees weeks 90..101 as targets or origins ---
    X_tr_eval, _ = make_frame(range(12, EVAL_ORIGIN), range(1, H + 1), EVAL_ORIGIN - 1)
    idx_tr_eval = [
        (si, t, h)
        for si in range(len(series_names))
        for t in range(12, EVAL_ORIGIN)
        for h in range(1, H + 1)
        if t + h <= EVAL_ORIGIN - 1
    ]
    y_tr_eval = np.array([y_mat[si, t + h] for si, t, h in idx_tr_eval], dtype=float)

    X_hold, hold_idx = [], []
    for si in range(len(series_names)):
        for h in range(1, H + 1):
            X_hold.append(make_row(si, EVAL_ORIGIN, h))
            hold_idx.append((si, EVAL_ORIGIN + h, h))
    X_hold = pd.DataFrame(X_hold, columns=FEATS)
    X_hold["category_code"] = X_hold["category_code"].astype(cat_dtype)
    y_hold = np.array([y_mat[si, t] for si, t, _ in hold_idx], dtype=float)

    lgb_eval = LGBMRegressor(
        n_estimators=300, learning_rate=0.03, num_leaves=7, min_child_samples=30,
        subsample=0.8, subsample_freq=1, colsample_bytree=1.0, reg_lambda=5.0,
        random_state=RNG, verbosity=-1, n_jobs=4,
    )
    lgb_eval.fit(X_tr_eval, y_tr_eval, categorical_feature=CAT_FEATS)
    xgb_eval = XGBRegressor(
        n_estimators=300, learning_rate=0.03, max_depth=3, min_child_weight=10,
        subsample=0.8, colsample_bytree=1.0, reg_lambda=5.0, random_state=RNG,
        enable_categorical=True, tree_method="hist", n_jobs=4,
    )
    xgb_eval.fit(X_tr_eval, y_tr_eval)

    pred_lgb = np.clip(lgb_eval.predict(X_hold), 0, None)
    pred_xgb = np.clip(xgb_eval.predict(X_hold), 0, None)

    # --- baselines (computed on Total series) ---
    total_si = 0
    total_hist = y_mat[total_si]
    base_preds = {
        "Seasonal Naive (same week last year)": np.array(
            [total_hist[EVAL_ORIGIN + h - 52] for h in range(1, H + 1)]
        ),
        "Naive (last week)": np.repeat(total_hist[EVAL_ORIGIN], H),
        "Moving Average (4 weeks)": np.repeat(np.mean(total_hist[EVAL_ORIGIN - 3: EVAL_ORIGIN + 1]), H),
        "LightGBM": pred_lgb[:H],
        "XGBoost": pred_xgb[:H],
    }
    total_actual = total_hist[EVAL_ORIGIN + 1: EVAL_ORIGIN + 1 + H]
    comparison = {k: reg_metrics(total_actual, v) for k, v in base_preds.items()}

    lgb_total_m = reg_metrics(total_actual, pred_lgb[:H])
    xgb_total_m = reg_metrics(total_actual, pred_xgb[:H])
    best_name = "LightGBM" if lgb_total_m["wmape"] <= xgb_total_m["wmape"] else "XGBoost"
    best_hold_preds = pred_lgb if best_name == "LightGBM" else pred_xgb
    print("  holdout comparison (Total, 12 weeks):")
    for k, v in comparison.items():
        print(f"    {k:36s} WMAPE {v['wmape']:6.2f}%  MAE {v['mae']:10,.0f}  RMSE {v['rmse']:10,.0f}")
    print(f"  best ML model: {best_name}")

    # --- full model for future 8-week forecast ---
    last_idx = n_weeks - 1
    origins_full = list(range(12, last_idx))
    rows, idx_full = [], []
    for si in range(len(series_names)):
        for t in origins_full:
            for h in range(1, FUTURE_H + 1):
                if t + h > last_idx:
                    continue
                rows.append(make_row(si, t, h))
                idx_full.append((si, t, h))
    X_full = pd.DataFrame(rows, columns=FEATS)
    X_full["category_code"] = X_full["category_code"].astype(cat_dtype)
    y_full = np.array([y_mat[si, t + h] for si, t, h in idx_full], dtype=float)

    lgb_final = LGBMRegressor(
        n_estimators=300, learning_rate=0.03, num_leaves=7, min_child_samples=30,
        subsample=0.8, subsample_freq=1, colsample_bytree=1.0, reg_lambda=5.0,
        random_state=RNG, verbosity=-1, n_jobs=4,
    )
    lgb_final.fit(X_full, y_full, categorical_feature=CAT_FEATS)
    xgb_final = XGBRegressor(
        n_estimators=300, learning_rate=0.03, max_depth=3, min_child_weight=10,
        subsample=0.8, colsample_bytree=1.0, reg_lambda=5.0, random_state=RNG,
        enable_categorical=True, tree_method="hist", n_jobs=4,
    )
    xgb_final.fit(X_full, y_full)

    lgb_lo = LGBMRegressor(
        objective="quantile", alpha=0.1, n_estimators=300, learning_rate=0.03,
        num_leaves=7, min_child_samples=30, subsample=0.8, subsample_freq=1,
        colsample_bytree=1.0, reg_lambda=5.0, random_state=RNG, verbosity=-1, n_jobs=4,
    )
    lgb_lo.fit(X_full, y_full, categorical_feature=CAT_FEATS)
    lgb_hi = LGBMRegressor(
        objective="quantile", alpha=0.9, n_estimators=300, learning_rate=0.03,
        num_leaves=7, min_child_samples=30, subsample=0.8, subsample_freq=1,
        colsample_bytree=1.0, reg_lambda=5.0, random_state=RNG, verbosity=-1, n_jobs=4,
    )
    lgb_hi.fit(X_full, y_full, categorical_feature=CAT_FEATS)

    fut_rows, fut_idx = [], []
    for si in range(len(series_names)):
        for h in range(1, FUTURE_H + 1):
            fut_rows.append(make_row(si, last_idx, h))
            fut_idx.append((si, h))
    X_fut = pd.DataFrame(fut_rows, columns=FEATS)
    X_fut["category_code"] = X_fut["category_code"].astype(cat_dtype)
    point_model = lgb_final if best_name == "LightGBM" else xgb_final
    fut_point = np.clip(point_model.predict(X_fut), 0, None)
    fut_lo = np.clip(lgb_lo.predict(X_fut), 0, None)
    fut_hi = np.clip(lgb_hi.predict(X_fut), 0, None)
    fut_lo = np.minimum(fut_lo, fut_point)
    fut_hi = np.maximum(fut_hi, fut_point)

    future_weeks = [dates[last_idx] + pd.Timedelta(days=7 * h) for h in range(1, FUTURE_H + 1)]

    # --- assemble series payload ---
    series_payload: dict[str, dict] = {}
    for si, name in enumerate(series_names):
        h_true = y_mat[si, EVAL_ORIGIN + 1: EVAL_ORIGIN + 1 + H]
        h_pred = best_hold_preds[si * H:(si + 1) * H]
        hist = [{"week": dates[i].strftime("%Y-%m-%d"), "actual": round(float(y_mat[si, i]), 2)}
                for i in range(n_weeks)]
        holdout = [
            {"week": dates[EVAL_ORIGIN + h].strftime("%Y-%m-%d"),
             "actual": round(float(h_true[h - 1]), 2),
             "predicted": round(float(h_pred[h - 1]), 2)}
            for h in range(1, H + 1)
        ]
        f_idx0 = si * FUTURE_H
        future = [
            {"week": future_weeks[h - 1].strftime("%Y-%m-%d"),
             "predicted": round(float(fut_point[f_idx0 + h - 1]), 2),
             "lower": round(float(fut_lo[f_idx0 + h - 1]), 2),
             "upper": round(float(fut_hi[f_idx0 + h - 1]), 2)}
            for h in range(1, FUTURE_H + 1)
        ]
        series_payload[name] = {
            "metrics": reg_metrics(h_true, h_pred),
            "history": hist,
            "holdout": holdout,
            "future": future,
        }

    imp = pd.Series(lgb_final.feature_importances_, index=FEATS).sort_values(ascending=False)
    imp = imp / imp.sum() * 100
    feature_importance = [
        {"feature": READABLE.get(k, k), "importance_pct": round(float(v), 2)}
        for k, v in imp.head(12).items()
    ]

    payload = {
        "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "target": "Weekly revenue (GBP)",
        "method": "Direct multi-horizon gradient boosting, pooled across categories + Total",
        "n_weeks_history": n_weeks,
        "holdout": {
            "origin_week": dates[EVAL_ORIGIN].strftime("%Y-%m-%d"),
            "start": dates[EVAL_ORIGIN + 1].strftime("%Y-%m-%d"),
            "end": dates[EVAL_ORIGIN + H].strftime("%Y-%m-%d"),
            "weeks": H,
        },
        "future_horizon_weeks": FUTURE_H,
        "best_model": best_name,
        "comparison": comparison,
        "feature_importance": feature_importance,
        "categories": series_names,
        "series": series_payload,
    }
    dump(payload, ART / "forecast.json")


# ===========================================================================
# 2) CUSTOMER SEGMENTATION
# ===========================================================================
SEGMENT_META = {
    "Champions": ("Best customers: bought recently, often, and spend the most.", "Reward & retain - loyalty perks, early access, VIP support."),
    "Loyal Customers": ("Consistent repeat buyers with strong spend.", "Upsell & cross-sell - bundles and loyalty tiers."),
    "New & Promising": ("Recent first-time buyers with limited history so far.", "Onboard & nurture - welcome series, second-purchase offer."),
    "At Risk": ("High past value but haven't purchased recently.", "Win back - personalised reactivation offer."),
    "Occasional / Regulars": ("Mid-value, mid-frequency buyers.", "Grow - category recommendations and targeted promotions."),
    "Hibernating": ("Low recency, low frequency, low spend.", "Low-cost reactivation - broad discounts only if profitable."),
}


def build_segments() -> pd.DataFrame:
    print("\n[2/5] Customer segmentation ...")
    cust = pd.read_parquet(OUT / "customer_features.parquet").copy()

    # RFM quintile scores (5 = best)
    cust["r_score"] = pd.qcut(cust["recency_days"].rank(method="first"), 5, labels=[5, 4, 3, 2, 1]).astype(int)
    cust["f_score"] = pd.qcut(cust["frequency"].rank(method="first"), 5, labels=[1, 2, 3, 4, 5]).astype(int)
    cust["m_score"] = pd.qcut(cust["monetary"].rank(method="first"), 5, labels=[1, 2, 3, 4, 5]).astype(int)

    X = np.column_stack([
        cust["recency_days"].to_numpy(dtype=float),
        np.log1p(cust["frequency"].to_numpy(dtype=float)),
        np.log1p(cust["monetary"].to_numpy(dtype=float)),
    ])
    Xs = StandardScaler().fit_transform(X)

    sil: dict[int, float] = {}
    for k in range(3, 8):
        km = KMeans(n_clusters=k, n_init=10, random_state=RNG)
        lab = km.fit_predict(Xs)
        sil[k] = round(float(silhouette_score(Xs, lab, sample_size=min(4000, len(Xs)), random_state=RNG)), 4)
    print("  silhouette scores:", sil)
    top_k = max(sil, key=lambda k: sil[k])
    # pick the largest k whose silhouette is within 0.05 of the best: actionable granularity
    best_k = max(k for k in sil if sil[k] >= sil[top_k] - 0.05)
    print(f"  chosen k = {best_k} (silhouette {sil[best_k]:.3f}; best k={top_k} = {sil[top_k]:.3f})")

    km = KMeans(n_clusters=best_k, n_init=10, random_state=RNG)
    cust["cluster"] = km.fit_predict(Xs)

    stats = cust.groupby("cluster").agg(
        n=("customer_id", "size"),
        recency=("recency_days", "mean"),
        frequency=("frequency", "mean"),
        monetary=("monetary", "mean"),
        r=("r_score", "mean"),
        f=("f_score", "mean"),
        m=("m_score", "mean"),
    )

    # Assign human-readable names, most valuable cluster first
    order = stats.assign(value=stats["r"] + stats["f"] + stats["m"]).sort_values("value", ascending=False).index.tolist()
    names: dict[int, str] = {}
    if order:
        names[order[0]] = "Champions"
    remaining = order[1:]
    if remaining:
        names[remaining[-1]] = "Hibernating"
        remaining = remaining[:-1]
    if remaining:
        # at-risk = highest monetary but lowest recency among the rest
        risk = max(remaining, key=lambda c: stats.loc[c, "m"] - stats.loc[c, "r"])
        if stats.loc[risk, "r"] <= 3.0:
            names[risk] = "At Risk"
            remaining = [c for c in remaining if c != risk]
    if remaining:
        new = max(remaining, key=lambda c: stats.loc[c, "r"] - stats.loc[c, "f"])
        if stats.loc[new, "r"] >= 3.5 and stats.loc[new, "f"] <= 3.0:
            names[new] = "New & Promising"
            remaining = [c for c in remaining if c != new]
    if remaining:
        loyal = max(remaining, key=lambda c: stats.loc[c, "f"] + stats.loc[c, "m"])
        if stats.loc[loyal, "r"] >= 3.0 and len(remaining) > 1:
            names[loyal] = "Loyal Customers"
            remaining = [c for c in remaining if c != loyal]
    for c in remaining:
        names[c] = "Occasional / Regulars"

    # de-duplicate any repeated names by suffixing
    seen: dict[str, int] = {}
    for c in sorted(names):
        nm = names[c]
        if nm in seen:
            seen[nm] += 1
            names[c] = f"{nm} {seen[nm]}"
        else:
            seen[nm] = 1
    cust["segment"] = cust["cluster"].map(names)
    print("  segment profile:")
    prof = cust.groupby("segment").agg(
        customers=("customer_id", "size"), recency=("recency_days", "mean"),
        frequency=("frequency", "mean"), monetary=("monetary", "mean"),
        r=("r_score", "mean"), f=("f_score", "mean"), m=("m_score", "mean"),
        revenue=("monetary", "sum"),
    ).sort_values("revenue", ascending=False)
    print(prof.round(1).to_string())

    total_rev = float(cust["monetary"].sum())
    palette = {
        "Champions": "#4734F6", "Loyal Customers": "#3B9181", "New & Promising": "#8B5CF6",
        "At Risk": "#F8AF1C", "Occasional / Regulars": "#3B82F6", "Hibernating": "#F43F5E",
    }

    segments = []
    for seg_name, g in cust.groupby("segment"):
        base = seg_name.split(" ")[0] if seg_name.startswith("Occasional") else seg_name
        desc, action = SEGMENT_META.get(base, SEGMENT_META["Occasional / Regulars"])
        if seg_name.endswith(("2", "3")):
            desc = desc + f" (variant {seg_name[-1]})"
        segments.append({
            "name": seg_name,
            "description": desc,
            "action": action,
            "customers": int(len(g)),
            "share_pct": round(len(g) / len(cust) * 100, 2),
            "revenue": round(float(g["monetary"].sum()), 2),
            "revenue_share_pct": round(float(g["monetary"].sum()) / total_rev * 100, 2),
            "avg_recency_days": round(float(g["recency_days"].mean()), 1),
            "avg_frequency": round(float(g["frequency"].mean()), 2),
            "avg_monetary": round(float(g["monetary"].mean()), 2),
            "avg_order_value": round(float(g["avg_order_value"].mean()), 2),
            "avg_products": round(float(g["n_products"].mean()), 1),
            "r_score": round(float(g["r_score"].mean()), 2),
            "f_score": round(float(g["f_score"].mean()), 2),
            "m_score": round(float(g["m_score"].mean()), 2),
            "color": palette.get(base, "#B4BDCA"),
        })
    segments.sort(key=lambda s: s["revenue"], reverse=True)

    rng = np.random.default_rng(RNG)
    sample_idx = rng.choice(len(cust), size=min(900, len(cust)), replace=False)
    points = [
        {
            "recency_days": int(cust.iloc[i]["recency_days"]),
            "frequency": int(cust.iloc[i]["frequency"]),
            "monetary": round(float(cust.iloc[i]["monetary"]), 2),
            "segment": cust.iloc[i]["segment"],
            "r": int(cust.iloc[i]["r_score"]),
            "f": int(cust.iloc[i]["f_score"]),
            "m": int(cust.iloc[i]["m_score"]),
        }
        for i in sample_idx
    ]

    payload = {
        "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "method": "RFM quintile scoring + K-Means (k = largest within 0.05 silhouette of best)",
        "k": best_k,
        "silhouette": sil[best_k],
        "silhouette_by_k": [{"k": k, "silhouette": v} for k, v in sil.items()],
        "features": ["recency_days", "log1p(frequency)", "log1p(monetary) (standardized)"],
        "snapshot_date": cust["snapshot_date"].iloc[0],
        "total_customers": int(len(cust)),
        "segments": segments,
        "points": points,
    }
    dump(payload, ART / "segments.json")

    keep = [
        "customer_id", "country", "recency_days", "frequency", "monetary", "total_units",
        "avg_order_value", "n_products", "tenure_days", "avg_days_between_orders",
        "avg_basket_units", "active_months", "is_uk",
        "r_score", "f_score", "m_score", "segment",
    ]
    return cust[keep].copy()


# ===========================================================================
# 3) CHURN + CLV
# ===========================================================================
FEATS_C = [
    "recency_days", "frequency", "monetary", "total_units", "avg_order_value",
    "n_products", "tenure_days", "avg_days_between_orders", "avg_basket_units",
    "active_months", "orders_last_90d", "spend_last_90d", "is_uk",
    "order_rate_month", "spend_per_month", "recency_ratio",
    "recent_spend_share", "recent_order_share",
]
READABLE_C = {
    "recency_days": "Recency (days since last order)", "frequency": "Order frequency",
    "monetary": "Total spend", "total_units": "Total units", "avg_order_value": "Avg order value",
    "n_products": "Unique products", "tenure_days": "Customer tenure",
    "avg_days_between_orders": "Avg days between orders", "avg_basket_units": "Avg basket size",
    "active_months": "Active months", "orders_last_90d": "Orders last 90 days",
    "spend_last_90d": "Spend last 90 days", "is_uk": "UK customer",
    "order_rate_month": "Orders per month", "spend_per_month": "Spend per month",
    "recency_ratio": "Recency vs usual order gap", "recent_spend_share": "Share of spend in last 90 days",
    "recent_order_share": "Share of orders in last 90 days",
}
CLV_READABLE = dict(READABLE_C)
CLV_READABLE["hist_monetary"] = "Historic total spend (reference)"


def add_ratio_features(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    months = np.maximum(d["tenure_days"].astype(float) / 30.0, 1.0)
    d["order_rate_month"] = d["frequency"].astype(float) / months
    d["spend_per_month"] = d["monetary"].astype(float) / months
    d["recency_ratio"] = d["recency_days"].astype(float) / np.maximum(
        d["avg_days_between_orders"].astype(float), 1.0
    )
    d["recent_spend_share"] = d["spend_last_90d"].astype(float) / np.maximum(
        d["monetary"].astype(float), 1.0
    )
    d["recent_order_share"] = d["orders_last_90d"].astype(float) / np.maximum(
        d["frequency"].astype(float), 1.0
    )
    return d


def build_churn_clv(seg_df: pd.DataFrame) -> pd.DataFrame:
    print("\n[3/5] Churn + CLV models ...")
    cm = pd.read_parquet(OUT / "customer_modeling.parquet").copy()
    cm = add_ratio_features(cm)
    X = cm[FEATS_C].astype(float)
    y_churn = cm["churn"].astype(int).to_numpy()
    y_clv = cm["future_spend_12m"].astype(float).to_numpy()

    tr_idx, te_idx = train_test_split(
        np.arange(len(cm)), test_size=0.2, random_state=RNG, stratify=y_churn
    )
    X_tr, X_te = X.iloc[tr_idx], X.iloc[te_idx]
    yc_tr, yc_te = y_churn[tr_idx], y_churn[te_idx]
    yv_tr, yv_te = y_clv[tr_idx], y_clv[te_idx]

    # ---------------- churn ----------------
    logreg = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))
    logreg.fit(X_tr, yc_tr)
    p_logreg = logreg.predict_proba(X_te)[:, 1]

    lgbc = LGBMClassifier(
        n_estimators=350, learning_rate=0.03, num_leaves=7, min_child_samples=30,
        subsample=0.8, subsample_freq=1, colsample_bytree=0.7, reg_lambda=5.0,
        random_state=RNG, verbosity=-1, n_jobs=4,
    )
    lgbc.fit(X_tr, yc_tr)
    p_lgb = lgbc.predict_proba(X_te)[:, 1]

    xgbc = XGBClassifier(
        n_estimators=350, learning_rate=0.03, max_depth=3, min_child_weight=10,
        subsample=0.8, colsample_bytree=0.7, reg_lambda=5.0, random_state=RNG,
        tree_method="hist", n_jobs=4,
    )
    xgbc.fit(X_tr, yc_tr)
    p_xgb = xgbc.predict_proba(X_te)[:, 1]

    def clf_metrics(y, p) -> dict:
        top_n = max(1, int(round(0.2 * len(y))))
        top_mask = np.argsort(p)[-top_n:]
        return {
            "roc_auc": round(float(roc_auc_score(y, p)), 4),
            "pr_auc": round(float(average_precision_score(y, p)), 4),
            "brier": round(float(brier_score_loss(y, p)), 4),
            "recall_top20pct": round(float(np.mean(y[top_mask])), 4),
            "accuracy": round(float(np.mean((p >= 0.5) == y)), 4),
        }

    churn_cmp = {
        "Logistic Regression (baseline)": clf_metrics(yc_te, p_logreg),
        "LightGBM": clf_metrics(yc_te, p_lgb),
        "XGBoost": clf_metrics(yc_te, p_xgb),
    }
    print("  churn holdout metrics:")
    for k, v in churn_cmp.items():
        print(f"    {k:32s} AUC {v['roc_auc']:.3f}  PR-AUC {v['pr_auc']:.3f}  "
              f"Brier {v['brier']:.3f}  Recall@20% {v['recall_top20pct']:.3f}")
    churn_candidates = {
        "Logistic Regression (baseline)": (p_logreg, logreg),
        "LightGBM": (p_lgb, lgbc),
        "XGBoost": (p_xgb, xgbc),
    }
    best_churn = max(churn_candidates, key=lambda k: churn_cmp[k]["roc_auc"])
    p_best = churn_candidates[best_churn][0]
    print(f"  best churn model: {best_churn} (AUC {churn_cmp[best_churn]['roc_auc']:.4f})")

    # calibration deciles on holdout
    cal_df = pd.DataFrame({"y": yc_te, "p": p_best})
    cal_df["bin"] = pd.qcut(cal_df["p"].rank(method="first"), 5, labels=False)
    calibration = []
    for b, g in cal_df.groupby("bin"):
        calibration.append({
            "bin": int(b) + 1, "mean_predicted": round(float(g["p"].mean()), 4),
            "actual_churn_rate": round(float(g["y"].mean()), 4), "n": int(len(g)),
        })

    # ---------------- CLV ----------------
    # Two-part ratio model: CLV = P(active next 12m) x historic spend x predicted growth ratio
    # The ratio regressor is trained only on customers who stayed active (churn == 0),
    # learning how much future spend relative to their historic spend each profile generates.
    active_tr = yc_tr == 0
    monetary_tr = cm["monetary"].iloc[tr_idx].to_numpy(dtype=float)
    monetary_te = cm["monetary"].iloc[te_idx].to_numpy(dtype=float)
    ratio_tr = yv_tr[active_tr] / np.maximum(monetary_tr[active_tr], 1.0)
    ratio_target = np.log1p(ratio_tr * 10.0)

    lgb_ratio = LGBMRegressor(
        n_estimators=300, learning_rate=0.03, num_leaves=7, min_child_samples=25,
        subsample=0.8, subsample_freq=1, colsample_bytree=1.0, reg_lambda=5.0,
        random_state=RNG, verbosity=-1, n_jobs=4,
    )
    lgb_ratio.fit(X_tr.loc[active_tr], ratio_target)
    ratio_hat_lgb = np.clip(np.expm1(lgb_ratio.predict(X_te)) / 10.0, 0, None)

    xgb_ratio = XGBRegressor(
        n_estimators=300, learning_rate=0.03, max_depth=3, min_child_weight=8,
        subsample=0.8, colsample_bytree=1.0, reg_lambda=5.0, random_state=RNG,
        tree_method="hist", n_jobs=4,
    )
    xgb_ratio.fit(X_tr.loc[active_tr], ratio_target)
    ratio_hat_xgb = np.clip(np.expm1(xgb_ratio.predict(X_te)) / 10.0, 0, None)

    p_active_te = 1.0 - p_best
    base_monetary = monetary_te
    base_zero = np.zeros_like(yv_te)

    def clv_metrics(y, p) -> dict:
        return {
            "mae": round(float(mean_absolute_error(y, p)), 2),
            "rmse": round(float(np.sqrt(mean_squared_error(y, p))), 2),
            "r2": round(float(r2_score(y, p)), 4),
        }

    clv_cmp = {
        "Zero spend baseline": clv_metrics(yv_te, base_zero),
        "Historic spend baseline": clv_metrics(yv_te, base_monetary),
        "Historic spend x P(active)": clv_metrics(yv_te, base_monetary * p_active_te),
        "Two-part ratio LightGBM": clv_metrics(yv_te, p_active_te * ratio_hat_lgb * monetary_te),
        "Two-part ratio XGBoost": clv_metrics(yv_te, p_active_te * ratio_hat_xgb * monetary_te),
    }
    print("  CLV holdout metrics:")
    for k, v in clv_cmp.items():
        print(f"    {k:28s} MAE {v['mae']:9,.1f}  RMSE {v['rmse']:10,.1f}  R2 {v['r2']:6.3f}")
    best_clv = min(
        ("Two-part ratio LightGBM", "Two-part ratio XGBoost"),
        key=lambda k: clv_cmp[k]["mae"],
    )
    print(f"  best CLV model: {best_clv}")

    # refit best models on ALL modeling data for scoring current customers
    if best_churn == "Logistic Regression (baseline)":
        churn_full = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))
    elif best_churn == "LightGBM":
        churn_full = LGBMClassifier(
            n_estimators=350, learning_rate=0.03, num_leaves=7, min_child_samples=30,
            subsample=0.8, subsample_freq=1, colsample_bytree=0.7, reg_lambda=5.0,
            random_state=RNG, verbosity=-1, n_jobs=4,
        )
    else:
        churn_full = XGBClassifier(
            n_estimators=350, learning_rate=0.03, max_depth=3, min_child_weight=10,
            subsample=0.8, colsample_bytree=0.7, reg_lambda=5.0, random_state=RNG,
            tree_method="hist", n_jobs=4,
        )
    churn_full.fit(X, y_churn)

    # refit best CLV ratio model on ALL active modeling customers
    if best_clv.endswith("LightGBM"):
        clv_full = LGBMRegressor(
            n_estimators=300, learning_rate=0.03, num_leaves=7, min_child_samples=25,
            subsample=0.8, subsample_freq=1, colsample_bytree=1.0, reg_lambda=5.0,
            random_state=RNG, verbosity=-1, n_jobs=4,
        )
    else:
        clv_full = XGBRegressor(
            n_estimators=300, learning_rate=0.03, max_depth=3, min_child_weight=8,
            subsample=0.8, colsample_bytree=1.0, reg_lambda=5.0, random_state=RNG,
            tree_method="hist", n_jobs=4,
        )
    active_all = y_churn == 0
    ratio_all = y_clv[active_all] / np.maximum(cm["monetary"].to_numpy(dtype=float)[active_all], 1.0)
    clv_full.fit(X.loc[active_all], np.log1p(ratio_all * 10.0))

    if best_churn == "Logistic Regression (baseline)":
        coefs = pd.Series(
            np.abs(churn_full.named_steps["logisticregression"].coef_[0]), index=FEATS_C
        )
        churn_imp = coefs.sort_values(ascending=False)
    else:
        churn_imp = pd.Series(churn_full.feature_importances_, index=FEATS_C).sort_values(ascending=False)
    churn_imp = churn_imp / churn_imp.sum() * 100
    clv_imp = pd.Series(clv_full.feature_importances_, index=FEATS_C).sort_values(ascending=False)
    clv_imp = clv_imp / clv_imp.sum() * 100

    # ---------------- score current customers ----------------
    tx = pd.read_parquet(OUT / "transactions.parquet", columns=["customer_id", "invoice", "invoice_date", "revenue"])
    tx = tx.dropna(subset=["customer_id"]).copy()
    tx["date"] = tx["invoice_date"].dt.normalize()
    snapshot = tx["date"].max() + pd.Timedelta(days=1)
    win = tx.loc[tx["date"] >= snapshot - pd.Timedelta(days=90)]
    gwin = win.groupby("customer_id")
    last90 = pd.DataFrame({
        "orders_last_90d": gwin["invoice"].nunique(),
        "spend_last_90d": gwin["revenue"].sum(),
    })

    seg = seg_df.set_index("customer_id")
    seg["orders_last_90d"] = last90["orders_last_90d"].reindex(seg.index).fillna(0)
    seg["spend_last_90d"] = last90["spend_last_90d"].reindex(seg.index).fillna(0.0)
    seg = seg.reset_index()
    seg = add_ratio_features(seg)

    X_serve = seg[FEATS_C].astype(float)
    seg["churn_prob"] = churn_full.predict_proba(X_serve)[:, 1].round(4)
    ratio_hat = np.clip(np.expm1(clv_full.predict(X_serve)) / 10.0, 0, None)
    clv_hat = (1.0 - seg["churn_prob"].to_numpy(dtype=float)) * seg["monetary"].to_numpy(dtype=float) * ratio_hat
    seg["clv_pred"] = np.clip(clv_hat, 0, None).round(2)
    seg["clv_to_monetary"] = (seg["clv_pred"] / seg["monetary"].replace(0, np.nan)).round(3)

    # risk bands + segment CLV summary (for dashboard)
    bins = [0, 0.25, 0.5, 0.75, 1.01]
    labels = ["Low", "Medium", "High", "Critical"]
    seg["risk_band"] = pd.cut(seg["churn_prob"], bins=bins, labels=labels, right=False).astype(str)
    band_rows = []
    for b in labels:
        g = seg.loc[seg["risk_band"] == b]
        band_rows.append({
            "band": b, "customers": int(len(g)),
            "share_pct": round(len(g) / len(seg) * 100, 1),
            "historic_revenue": round(float(g["monetary"].sum()), 2),
            "avg_churn_prob": round(float(g["churn_prob"].mean()), 4),
            "avg_clv": round(float(g["clv_pred"].mean()), 2),
        })

    seg_clv = []
    for sname, g in seg.groupby("segment"):
        seg_clv.append({
            "segment": sname, "customers": int(len(g)),
            "avg_clv": round(float(g["clv_pred"].mean()), 2),
            "avg_hist_monetary": round(float(g["monetary"].mean()), 2),
            "avg_churn_prob": round(float(g["churn_prob"].mean()), 4),
        })
    seg_clv.sort(key=lambda r: r["avg_clv"], reverse=True)

    # top tables for the page
    top_risk = (
        seg.sort_values(["churn_prob", "monetary"], ascending=[False, False])
        .head(30)[["customer_id", "country", "segment", "churn_prob", "clv_pred", "monetary",
                   "recency_days", "frequency"]]
        .to_dict(orient="records")
    )
    top_clv = (
        seg.sort_values("clv_pred", ascending=False)
        .head(30)[["customer_id", "country", "segment", "clv_pred", "monetary",
                   "frequency", "recency_days", "churn_prob"]]
        .to_dict(orient="records")
    )
    top_risk_targets = (
        seg.loc[(seg["churn_prob"] >= 0.6) & (seg["monetary"] >= seg["monetary"].median())]
        .sort_values("clv_pred", ascending=False)
        .head(10)[["customer_id", "segment", "churn_prob", "clv_pred", "monetary", "recency_days"]]
        .to_dict(orient="records")
    )

    payload = {
        "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "modeling_setup": {
            "train_customers": int(len(tr_idx)), "test_customers": int(len(te_idx)),
            "feature_window": "Dec 2009 - Nov 2010",
            "label_window": "Dec 2010 - Nov 2011 (12 months)",
            "churn_rate_test": round(float(yc_te.mean()), 4),
            "features": [READABLE_C[f] for f in FEATS_C],
        },
        "churn": {
            "best_model": best_churn,
            "comparison": churn_cmp,
            "calibration": calibration,
            "feature_importance": [
                {"feature": READABLE_C[k], "importance_pct": round(float(v), 2)}
                for k, v in churn_imp.head(10).items()
            ],
            "risk_bands": band_rows,
        },
        "clv": {
            "best_model": best_clv,
            "method": "Two-part: P(active next 12m) x historic spend x LightGBM growth ratio (trained on retained customers)",
            "comparison": clv_cmp,
            "feature_importance": [
                {"feature": READABLE_C[k], "importance_pct": round(float(v), 2)}
                for k, v in clv_imp.head(10).items()
            ],
            "segment_clv": seg_clv,
            "total_predicted_clv": round(float(seg["clv_pred"].sum()), 2),
            "avg_predicted_clv": round(float(seg["clv_pred"].mean()), 2),
        },
        "top_risk": top_risk,
        "top_clv": top_clv,
        "priority_winback_targets": top_risk_targets,
    }
    dump(payload, ART / "churn_clv.json")
    seg.to_parquet(ART / "customer_scores.parquet", index=False)
    print(f"  wrote {(ART / 'customer_scores.parquet').relative_to(ROOT)} "
          f"({(ART / 'customer_scores.parquet').stat().st_size / 1024:.1f} KB)")
    return seg


# ===========================================================================
# 4) PRICE ELASTICITY
# ===========================================================================
def build_elasticity() -> None:
    print("\n[4/5] Price elasticity ...")
    tx = pd.read_parquet(OUT / "transactions.parquet", columns=["stock_code", "category", "quantity", "revenue", "invoice_date"])
    tx["date"] = tx["invoice_date"].dt.normalize()
    tx["week_start"] = tx["date"] - pd.to_timedelta(tx["date"].dt.day_of_week, unit="D")
    tx = tx.loc[(tx["week_start"] >= "2009-12-07") & (tx["week_start"] <= "2011-11-28")]
    iw = (
        tx.groupby(["stock_code", "category", "week_start"], as_index=False)
        .agg(units=("quantity", "sum"), revenue=("revenue", "sum"))
    )
    iw["price"] = iw["revenue"] / iw["units"]
    iw = iw.loc[(iw["units"] > 0) & (iw["price"] > 0)].copy()

    # keep products with enough weeks and real price variation
    grp = iw.groupby("stock_code")
    iw["n_weeks"] = grp["week_start"].transform("nunique")
    iw["p_std"] = grp["price"].transform("std")
    iw["p_mean"] = grp["price"].transform("mean")
    iw["p_cv"] = iw["p_std"] / iw["p_mean"]
    panel = iw.loc[(iw["n_weeks"] >= 15) & (iw["p_cv"] > 0.02)].copy()
    print(f"  panel: {len(panel):,} item-weeks | {panel['stock_code'].nunique()} items with price variation")

    panel["ly"] = np.log(panel["units"])
    panel["lx"] = np.log(panel["price"])
    panel["y_dm"] = panel["ly"] - panel.groupby("stock_code")["ly"].transform("mean")
    panel["x_dm"] = panel["lx"] - panel.groupby("stock_code")["lx"].transform("mean")
    # drop items with (near) zero price variance after filtering
    sx = panel.groupby("stock_code")["x_dm"].transform(lambda s: float(np.sum(s ** 2)))
    panel = panel.loc[sx > 1e-8].copy()

    def estimate(df: pd.DataFrame) -> dict:
        n_items = df["stock_code"].nunique()
        n_obs = len(df)
        sxx = float(np.sum(df["x_dm"] ** 2))
        sxy = float(np.sum(df["x_dm"] * df["y_dm"]))
        dof = max(n_obs - n_items - 1, 1)
        if sxx <= 1e-9 or n_obs < 30:
            return {"elasticity": None, "se": None, "t_stat": None, "n_items": n_items, "n_obs": n_obs}
        beta = sxy / sxx
        resid = df["y_dm"] - beta * df["x_dm"]
        sigma2 = float(np.sum(resid ** 2)) / dof
        se = float(np.sqrt(sigma2 / sxx))
        return {
            "elasticity": beta, "se": se, "t_stat": beta / se if se > 0 else None,
            "n_items": n_items, "n_obs": n_obs,
        }

    overall = estimate(panel)
    overall_elast = float(overall["elasticity"]) if overall["elasticity"] is not None else -1.5
    overall_used = float(np.clip(overall_elast, -4.0, -0.5))
    print(f"  overall elasticity: {overall_elast:.3f} (se {overall['se']:.3f}, "
          f"t {overall['t_stat']:.1f}, {overall['n_items']} items)")

    by_cat = []
    for cat in sorted(iw["category"].unique()):
        sub = panel.loc[panel["category"] == cat]
        est = estimate(sub)
        raw = est["elasticity"]
        if raw is not None and np.isfinite(raw):
            raw = float(raw)
        else:
            raw = None
        conf = "low"
        t = est["t_stat"]
        if raw is not None and t is not None and t < -3 and est["n_items"] >= 20:
            conf = "high"
        elif raw is not None and t is not None and t < -1.5 and est["n_items"] >= 8:
            conf = "medium"
        if raw is not None and conf != "low" and raw < -0.3:
            used = float(np.clip(raw, -4.0, -0.5))
            source = "estimated"
        else:
            used = overall_used
            source = "pooled fallback"
        by_cat.append({
            "category": cat,
            "elasticity": round(used, 3),
            "raw_elasticity": None if raw is None else round(raw, 3),
            "source": source,
            "confidence": conf,
            "t_stat": None if t is None else round(float(t), 2),
            "n_items": int(est["n_items"]),
            "n_obs": int(est["n_obs"]),
        })

    # base weekly revenue (last 4 weeks of history) for the simulator
    weekly = pd.read_parquet(OUT / "weekly_category.parquet")
    weekly["week_start"] = pd.to_datetime(weekly["week_start"])
    last4 = weekly.loc[weekly["week_start"] >= weekly["week_start"].max() - pd.Timedelta(days=21)]
    base_rev = last4.groupby("category")["revenue"].sum().div(4.0)
    base_rev["Total"] = last4["revenue"].sum() / 4.0
    base_rev_map = {k: round(float(v), 2) for k, v in base_rev.items()}

    payload = {
        "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "method": "Within-item fixed-effects log-log regression: log(units) ~ log(price); weekly item panel",
        "overall": {
            "elasticity": round(overall_elast, 3),
            "used_elasticity": round(overall_used, 3),
            "se": None if overall["se"] is None else round(float(overall["se"]), 3),
            "t_stat": None if overall["t_stat"] is None else round(float(overall["t_stat"]), 2),
            "n_items": int(overall["n_items"]), "n_obs": int(overall["n_obs"]),
        },
        "by_category": by_cat,
        "base_weekly_revenue_last4w": base_rev_map,
        "simulator_note": (
            "Simulator assumes constant price elasticity per category: units scale as "
            "(price multiplier)^elasticity. Costs are held at (1 - margin). "
            "Elasticities come from historical within-product price variation and are "
            "clipped to [-4, -0.5]; low-confidence categories fall back to the pooled estimate."
        ),
    }
    dump(payload, ART / "elasticity.json")
    print("  category elasticities:")
    for r in by_cat:
        print(f"    {r['category']:24s} used {r['elasticity']:6.2f}  raw {str(r['raw_elasticity']):>7s}  "
              f"conf {r['confidence']:6s}  items {r['n_items']:3d}")


def main() -> None:
    t0 = time.time()
    build_forecast()
    seg = build_segments()
    build_churn_clv(seg)
    build_elasticity()
    print(f"\n[5/5] All artifacts in backend/artifacts/ | total time {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
