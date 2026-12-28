"""Shared configuration, paths and helpers for the RetailPulse pipeline.

The pipeline is identical for the built-in UCI demo and for uploaded workspaces;
only the paths and the ``PipelineConfig`` differ.  Every stage therefore writes
exclusively inside the processed/artifact directories it is given.
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DEMO_RAW = ROOT / "data" / "raw" / "online_retail_II.xlsx"
DEMO_PROCESSED = ROOT / "data" / "processed"
DEMO_ARTIFACTS = ROOT / "backend" / "artifacts"
WORKSPACES_DIR = ROOT / "data" / "workspaces"

# Minimum-data rules (Phase 1 spec section 4.4).  Kept in one place so the
# manifest, the UI copy and the tests all agree.
MIN_FORECAST_WEEKS = 60
MIN_FORECAST_WEEKS_WITH_REVENUE = 40
MIN_SEGMENT_CUSTOMERS = 100
MIN_CHURN_MODELING_CUSTOMERS = 200
MIN_CHURN_CLASS_COUNT = 60
MIN_ELASTICITY_ITEMS = 3
MIN_ITEM_WEEKS = 8

ProgressFn = Callable[[str, int, str], None]


def _noop_progress(stage: str, pct: int, message: str = "") -> None:
    return None


@dataclass
class PipelineConfig:
    """Everything that can vary between datasets/workspaces."""

    is_demo: bool = True
    workspace_id: str = "demo"
    workspace_name: str = "UCI Online Retail II"
    dataset_label: str = "UCI Online Retail II"
    currency: str = "GBP"
    currency_symbol: str = "£"
    default_margin_pct: float = 35.0
    forecast_horizon_weeks: int = 8
    outcome_months: int = 12
    remove_exact_duplicates: bool = True
    return_prefix: str = "C"
    category_mode: str = "auto"
    source_rows: int = 0
    mapped_fields: list[str] = field(default_factory=list)

    @classmethod
    def from_meta(cls, meta: dict[str, Any]) -> "PipelineConfig":
        """Build a config from a workspace.json-style dict or overrides."""
        cfg = meta.get("config") or {}
        kind = meta.get("kind", "uploaded")
        is_demo = kind == "demo" or meta.get("id") == "demo"
        defaults = {
            "is_demo": is_demo,
            "workspace_id": meta.get("id", "demo"),
            "workspace_name": meta.get("name", "UCI Online Retail II"),
            "dataset_label": meta.get("source", {}).get("dataset_label", "your dataset"),
            "currency": cfg.get("currency", "GBP"),
            "currency_symbol": cfg.get("currency_symbol", "£"),
            "default_margin_pct": float(cfg.get("default_margin_pct", 35.0)),
            "forecast_horizon_weeks": int(cfg.get("forecast_horizon_weeks", 8)),
            "outcome_months": int(cfg.get("outcome_months", 12)),
            "remove_exact_duplicates": bool(cfg.get("remove_exact_duplicates", True)),
            "return_prefix": str(cfg.get("return_prefix", "C" if is_demo else "")),
            "category_mode": str(cfg.get("category_mode", "auto")),
        }
        if is_demo:
            defaults["return_prefix"] = "C"
        if not is_demo and cfg.get("return_prefix") is None:
            defaults["return_prefix"] = ""
        if "mapped_fields" not in defaults:
            mapping = meta.get("mapping") or {}
            defaults["mapped_fields"] = [k for k, v in mapping.items() if v]
        return cls(**defaults)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def module_entry(
    available: bool,
    reason: str | None = None,
    warnings: list[str] | None = None,
    low_confidence: bool = False,
) -> dict[str, Any]:
    return {
        "available": bool(available),
        "reason": None if available else (reason or "Not enough data for this module."),
        "warnings": list(warnings or []),
        "low_confidence": bool(low_confidence),
    }


def workspace_has_warnings(manifest: dict[str, Any]) -> bool:
    """True when a workspace is usable but at least one module is unavailable/low confidence."""
    core = ("overview", "forecast", "segments", "churn_clv", "elasticity")
    for name in core:
        m = manifest.get(name) or {}
        if name == "overview":
            continue
        if not m.get("available"):
            return True
        if m.get("warnings") or m.get("low_confidence"):
            return True
    return False


def atomic_write_json(path: Path, obj: Any) -> None:
    """Write JSON atomically so API readers never see a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False, default=_json_default)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _json_default(o: Any) -> Any:
    try:
        import numpy as np

        if isinstance(o, np.integer):
            return int(o)
        if isinstance(o, np.floating):
            return round(float(o), 6)
        if isinstance(o, np.bool_):
            return bool(o)
    except Exception:
        pass
    if isinstance(o, pd.Timestamp):
        return o.strftime("%Y-%m-%d")
    if isinstance(o, Path):
        return str(o)
    return str(o)


def full_week_bounds(min_date: pd.Timestamp, max_date: pd.Timestamp) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
    """Monday starts of the first and last complete (Mon-Sun) weeks in a date range."""
    min_d = pd.Timestamp(min_date).normalize()
    max_d = pd.Timestamp(max_date).normalize()
    week_min = min_d + pd.Timedelta(days=(7 - min_d.weekday()) % 7)
    # Monday of the last complete Mon-Sun week: the Monday on or before max_d,
    # minus a week unless max_d itself is a Sunday.
    week_max = max_d - pd.Timedelta(days=max_d.weekday() + (0 if max_d.weekday() == 6 else 7))
    if week_min > week_max:
        return None, None
    return week_min, week_max


def month_span(start: pd.Timestamp, end: pd.Timestamp) -> int:
    """Whole calendar months between two dates (inclusive month count minus 1)."""
    s = pd.Timestamp(start)
    e = pd.Timestamp(end)
    return (e.year - s.year) * 12 + (e.month - s.month)


class PipelineError(Exception):
    """A user-facing pipeline failure with a short, safe message."""
