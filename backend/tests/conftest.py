"""Shared pytest fixtures for the RetailPulse backend suite.

Tests never touch ``data/workspaces`` in the working tree: ``RP_WORKSPACES_ROOT`` points
the workspace store (and every pipeline subprocess it launches) at a throw-away temp dir.
The built-in demo workspace is read-only and is still served from ``data/processed`` and
``backend/artifacts``.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "pipeline")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_TMP_WORKSPACES = tempfile.mkdtemp(prefix="rp-pytest-ws-")
os.environ["RP_WORKSPACES_ROOT"] = _TMP_WORKSPACES
os.environ.setdefault("RP_MAX_CONCURRENT_JOBS", "1")

from fastapi.testclient import TestClient  # noqa: E402

import app.jobs as job_mod  # noqa: E402
import app.main as main_mod  # noqa: E402
import app.workspaces as ws  # noqa: E402

assert Path(str(ws.WORKSPACES_ROOT)).resolve() == Path(_TMP_WORKSPACES).resolve(), (
    "RP_WORKSPACES_ROOT must be set before app.workspaces is imported"
)


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001
    try:
        job_mod.MANAGER.wait_idle(timeout=20)
    except Exception:  # noqa: BLE001
        pass
    shutil.rmtree(_TMP_WORKSPACES, ignore_errors=True)


@pytest.fixture(scope="session")
def client():
    with TestClient(main_mod.app) as c:
        yield c
    job_mod.MANAGER.wait_idle(timeout=30)


def wait_job(client: TestClient, ws_id: str, job_id: str, timeout: float = 240.0) -> dict:
    """Poll a job until it reaches a terminal state; fails the test on timeout."""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = client.get(f"/api/workspaces/{ws_id}/jobs/{job_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last["state"] in ("succeeded", "failed"):
            return last
        time.sleep(0.2)
    raise AssertionError(f"job {job_id} did not finish within {timeout}s (last={last})")


@pytest.fixture(scope="session")
def workspace_factory(client):
    """Create workspaces for a test module and return helpers to seed samples/upload CSV."""

    def sample(sample_id: str) -> tuple[str, dict]:
        r = client.post(f"/api/workspaces/samples/{sample_id}")
        assert r.status_code == 201, r.text
        body = r.json()
        ws_id = body["workspace"]["id"]
        job = wait_job(client, ws_id, body["job_id"])
        assert job["state"] == "succeeded", job
        return ws_id, client.get(f"/api/workspaces/{ws_id}").json()

    def upload_csv(csv_text: str, filename: str = "orders.csv", *, create: bool = True,
                   mapping: dict | None = None, config: dict | None = None, name: str = "Upload Test"):
        r = client.post(
            "/api/workspaces/uploads",
            files={"file": (filename, csv_text.encode("utf-8"), "text/csv")},
        )
        assert r.status_code == 200, r.text
        intro = r.json()
        if not create:
            return intro, r
        body = {
            "upload_id": intro["upload_id"],
            "name": name,
            "mapping": mapping if mapping is not None else intro["suggested_mapping"],
            "config": config or {},
            "date_format": "auto",
        }
        r2 = client.post("/api/workspaces", json=body)
        assert r2.status_code == 201, r2.text
        created = r2.json()
        ws_id = created["workspace"]["id"]
        job = wait_job(client, ws_id, created["job_id"])
        return ws_id, job, client.get(f"/api/workspaces/{ws_id}").json()

    return {"sample": sample, "upload_csv": upload_csv}


def make_canonical(n_weeks: int = 80, n_customers: int = 160, *, seed: int = 7,
                   with_customer: bool = True, with_category: bool = False) -> "pd.DataFrame":
    """Deterministic canonical order lines for fast prepare_data() unit tests."""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(seed)
    start = pd.Timestamp("2022-01-03")  # a Monday
    rows = []
    invoice_no = 100000
    for w in range(n_weeks):
        week_start = start + pd.Timedelta(days=7 * w)
        for c in range(n_customers):
            if rng.random() < 0.55:
                continue
            invoice_no += 1
            for _ in range(int(rng.integers(1, 3))):
                sku = int(rng.integers(1, 25))
                qty = int(rng.integers(1, 6))
                base_price = 4.0 + (sku % 7) * 1.5
                price = round(base_price * (1 + rng.normal(0, 0.12)), 2)
                price = max(0.5, price)
                day = week_start + pd.Timedelta(days=int(rng.integers(0, 7)))
                rows.append({
                    "invoice": f"INV{invoice_no}",
                    "stock_code": f"SKU{sku:03d}",
                    "description": f"Product {sku}",
                    "quantity": float(qty),
                    "invoice_date": day,
                    "price": float(price),
                    "customer_id": (c + 1) if with_customer else pd.NA,
                    "country": "United Kingdom",
                    "category": (f"Cat {sku % 4}" if with_category else ""),
                    "is_return": False,
                })
    df = pd.DataFrame(rows)
    df["customer_id"] = df["customer_id"].astype("Int64") if with_customer else pd.Series([pd.NA] * len(df), dtype="Int64")
    return df
