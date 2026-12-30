"""Deterministic synthetic sample datasets for RetailPulse Phase 1.

Three small, realistic order exports are generated in memory (fixed seeds) and
seeded into workspaces through the same normalization + pipeline path as uploads:

* ``grocery-growth``       - 114 weeks, 5 categories, 420 customers, GBP, 12-month outcome window
* ``fashion-dtc``          - 86 weeks, 4 categories, 340 customers, USD, 6-month outcome window
* ``kiosk-no-customers``   - 72 weeks, 2 categories, no customer IDs (shows graceful module limits)

Each sample defines its raw source columns and a preset mapping + configuration so
the review step can show exactly which fields feed the canonical schema.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .generate import SAMPLE_PRESETS, build_sample

__all__ = ["SAMPLE_PRESETS", "list_samples", "get_sample", "build_sample", "seed_sample"]


def list_samples() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for sid, spec in SAMPLE_PRESETS.items():
        raw = build_sample(sid)
        out.append({
            "id": sid,
            "name": spec["name"],
            "vertical": spec["vertical"],
            "description": spec["description"],
            "currency": spec["currency"],
            "currency_symbol": spec["currency_symbol"],
            "rows": int(len(raw)),
            "weeks": int(spec["n_weeks"]),
            "start": (pd.Timestamp(spec["start"])).strftime("%Y-%m-%d"),
            "end": (pd.Timestamp(spec["start"]) + pd.Timedelta(days=spec["n_weeks"] * 7 - 1)).strftime("%Y-%m-%d"),
            "customers": int(spec["n_customers"]) if spec.get("has_customers") else 0,
            "categories": sorted({s[2] for s in spec["skus"]}),
            "products": len(spec["skus"]),
            "includes_customer_id": bool(spec.get("has_customers")),
            "preset_mapping": {k: v for k, v in spec["mapping"].items() if v},
            "preset_config": dict(spec["config"]),
            "highlights": list(spec.get("highlights") or []),
        })
    return out


def get_sample(sample_id: str) -> dict[str, Any]:
    if sample_id not in SAMPLE_PRESETS:
        raise KeyError(sample_id)
    spec = SAMPLE_PRESETS[sample_id]
    return {
        "id": sample_id,
        "name": spec["name"],
        "description": spec["description"],
        "mapping": dict(spec["mapping"]),
        "config": dict(spec["config"]),
        "dataset_label": spec["dataset_label"],
    }


def seed_sample(
    sample_id: str,
    enqueue: bool = True,
    on_created: Any | None = None,
    created_by: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Normalize a sample and create a new workspace + queued v1 job."""
    import importlib
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    app_dir = root / "backend" / "app"
    pipeline_dir = root / "backend" / "pipeline"
    for p in (str(app_dir), str(pipeline_dir)):
        if p not in sys.path:
            sys.path.insert(0, p)
    try:
        uploads = importlib.import_module("app.uploads")
        ws = importlib.import_module("app.workspaces")
        normalize = importlib.import_module("app.normalize")
    except ImportError:  # direct script execution
        uploads = importlib.import_module("uploads")
        ws = importlib.import_module("workspaces")
        normalize = importlib.import_module("normalize")

    sample = get_sample(sample_id)
    raw = build_sample(sample_id)
    canonical, report = normalize.normalize_frame(raw, sample["mapping"], {"date_format": "auto"})
    del raw
    config = ws.normalize_config(sample["config"], base=ws.DEFAULT_CONFIG)
    existing = {w["name"] for w in ws.list_workspaces()}
    base_name = sample["name"]
    name = base_name
    n = 2
    while name in existing:
        name = f"{base_name} ({n})"
        n += 1
    source = {
        "dataset_label": sample["dataset_label"],
        "sample_id": sample_id,
        "filename": None,
        "size_bytes": None,
        "rows_raw": report.get("rows_raw"),
    }
    mapping_summary = [
        {"field": f["key"], "label": f["label"], "column": sample["mapping"].get(f["key"])}
        for f in normalize.CANONICAL_FIELDS
    ]
    meta, job = uploads._create_workspace_from_canonical(
        name=name, kind="sample", source=source, config=config,
        mapping={k: v for k, v in sample["mapping"].items() if v},
        mapping_summary=mapping_summary, canonical=canonical, normalize_report=report,
        extra_source={"sample_id": sample_id}, enqueue=enqueue,
        on_created=on_created, created_by=created_by,
    )
    return meta, job
