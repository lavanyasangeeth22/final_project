"""API tests: workspace CRUD/isolation, upload validation, jobs, exports, assistant scoping."""
from __future__ import annotations

import csv
import io
import json
import os
import time
from pathlib import Path

import pandas as pd
import pytest

from conftest import make_canonical, wait_job
import app.assistant as assistant_mod
import app.jobs as job_mod
import app.uploads as upload_mod
import app.workspaces as ws

ROOT = Path(__file__).resolve().parents[2]
BASELINE = json.loads((Path(__file__).parent / "data" / "demo_baseline.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _small_csv(weeks: int = 16, customers: int = 24) -> tuple[str, dict]:
    """Small upload with a revenue column, string customer IDs and mixed categories."""
    rows = []
    start = pd.Timestamp("2023-01-02")
    inv = 5000
    for w in range(weeks):
        for c in range(customers):
            if (w + c) % 3 == 0:
                rows.append({
                    "Order ID": f"SO-{inv}", "Order Date": (start + pd.Timedelta(days=7 * w + (c % 6))).strftime("%Y-%m-%d"),
                    "Product": ["Mug", "Tea", "Cup", "Plate"][(w + c) % 4],
                    "Quantity": 1 + (c % 3), "Revenue": round((1 + (c % 3)) * (3.5 + (c % 4)), 2),
                    "Customer ID": f"CUST-{c:03d}", "Country": ["UK", "US", "DE"][c % 3],
                    "Category": ["Home", "Kitchen"][(w + c) % 2],
                })
                inv += 1
    # one negative-quantity return line and one exact duplicate line
    rows.append({"Order ID": "SO-RET1", "Order Date": "2023-02-01", "Product": "Mug", "Quantity": -1, "Revenue": -5.0,
                 "Customer ID": "CUST-001", "Country": "UK", "Category": "Home"})
    rows.append(dict(rows[0]))
    df = pd.DataFrame(rows)
    canonical = {
        "invoice": "Order ID", "invoice_date": "Order Date", "description": "Product", "quantity": "Quantity",
        "revenue": "Revenue", "customer_id": "Customer ID", "country": "Country", "category": "Category",
    }
    return df.to_csv(index=False), canonical


def _xlsx_bytes() -> bytes:
    wb = io.BytesIO()
    with pd.ExcelWriter(wb, engine="openpyxl") as xw:
        pd.DataFrame({"Notes": ["cover sheet"]}).to_excel(xw, sheet_name="Read me", index=False)
        df = pd.DataFrame({
            "Order ID": ["X1", "X2", "X3"],
            "Order Date": ["2023-01-03", "2023-01-05", "2023-01-09"],
            "Product": ["Mug", "Tea", "Mug"],
            "Quantity": [1, 2, 1],
            "Revenue": [4.0, 6.0, 4.0],
            "Customer ID": [1, 2, 1],
        })
        df.to_excel(xw, sheet_name="Orders", index=False)
    return wb.getvalue()


def _new_record(ws_id: str | None = None, name: str = "Temp workspace") -> dict:
    manifest = {k: {"available": k in ("overview", "insights", "assistant"), "reason": None, "warnings": [], "low_confidence": False}
                for k in ws.MODULE_LABELS}
    return ws.create_workspace_record(
        name=name, kind="uploaded", source={"dataset_label": name, "rows_raw": 0},
        config=ws.normalize_config({}, base=ws.DEFAULT_CONFIG), mapping=None, mapping_summary=None,
        manifest=manifest, windows=None, categories=None, counts=None, quality=None, normalize_report=None,
        workspace_id=ws_id,
    )


def _write_empty_source(ws_id: str) -> None:
    cols = ["invoice", "stock_code", "description", "quantity", "invoice_date", "price", "customer_id", "country", "category", "is_return"]
    pd.DataFrame({c: pd.Series(dtype="object") for c in cols}).to_parquet(ws.workspace_dir(ws_id) / "source" / "normalized.parquet", index=False)


# ---------------------------------------------------------------------------
# Session fixtures: two real pipeline runs (grocery happy path + kiosk no customers)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def grocery(client, workspace_factory):
    ws_id, detail = workspace_factory["sample"]("grocery-growth")
    return ws_id, detail


@pytest.fixture(scope="module")
def kiosk(client, workspace_factory):
    ws_id, detail = workspace_factory["sample"]("kiosk-no-customers")
    return ws_id, detail


# ---------------------------------------------------------------------------
# Demo + list contract
# ---------------------------------------------------------------------------
def test_workspace_list_contract_includes_readonly_demo(client):
    r = client.get("/api/workspaces")
    assert r.status_code == 200
    items = r.json()["items"]
    demo = next(x for x in items if x["id"] == "demo")
    assert demo["readonly"] is True and demo["kind"] == "demo" and demo["state"] == "ready"
    assert all(demo["modules_summary"].values())
    for key in ("name", "currency", "currency_symbol", "active_version", "needs_rerun", "warnings"):
        assert key in demo
    assert demo["needs_rerun"] is False


def test_demo_workspace_detail_and_readonly_mutations(client):
    d = client.get("/api/workspaces/demo").json()
    assert d["id"] == "demo" and d["readonly"] is True and d["active_version"] == "demo"
    assert set(ws.CONDITIONAL_MODULES) <= set(d["manifest"])
    assert d["config"]["currency"] == "GBP" and d["config"]["return_prefix"] == "C"
    assert d["latest_job"] is None and d["jobs"] == []

    for method, path, body in [
        ("patch", "/api/workspaces/demo", {"name": "Renamed"}),
        ("delete", "/api/workspaces/demo", None),
        ("post", "/api/workspaces/demo/run", None),
    ]:
        r = getattr(client, method)(path, json=body) if body is not None else getattr(client, method)(path)
        assert r.status_code == 403, (method, r.text)
        assert "detail" in r.json()


def test_unknown_and_invalid_workspace_ids_return_404(client):
    for ws_id in ("ws_0000000000", "not-a-workspace", "..%2Fdemo"):
        r = client.get(f"/api/workspaces/{ws_id}")
        assert r.status_code == 404, (ws_id, r.text)
        assert r.json()["detail"]
    r = client.get("/api/overview", params={"workspace": "ws_0000000000"})
    assert r.status_code == 404
    r = client.get("/api/insights", params={"workspace": "ws_0000000000"})
    assert r.status_code == 404
    r = client.post("/api/simulate/pricing", params={"workspace": "ws_0000000000"}, json={})
    assert r.status_code == 404
    r = client.get("/api/workspaces/uploads/up_000000000000")
    assert r.status_code == 404
    r = client.get("/api/samples/nope")
    assert r.status_code == 404
    r = client.post("/api/workspaces/samples/nope")
    assert r.status_code == 404


def test_demo_endpoints_match_baseline_snapshot(client):
    overview = client.get("/api/overview").json()
    assert overview["workspace"] == "demo" and overview["version"] == "demo"
    for key, val in BASELINE["kpis"].items():
        assert overview["kpis"][key] == val, key
    for key, val in BASELINE["quality"].items():
        assert overview["quality"][key] == val, key
    # explicit workspace=demo behaves the same as the default
    assert client.get("/api/overview", params={"workspace": "demo"}).json()["kpis"]["total_revenue"] == BASELINE["kpis"]["total_revenue"]

    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["workspace"] == "demo" and all(health["artifacts"].values())

    fc = client.get("/api/forecast").json()
    assert fc["workspace"] == "demo" and "Total" in fc["series"] and fc["future_horizon_weeks"] >= 4
    fc_total = client.get("/api/forecast", params={"series": "total"}).json()
    assert list(fc_total["series"].keys()) == ["Total"]
    assert client.get("/api/forecast", params={"series": "No Such Series"}).status_code == 404

    seg = client.get("/api/segments").json()
    assert seg["workspace"] in (None, "demo") or "segments" in seg
    assert client.get("/api/churn-clv").status_code == 200
    assert client.get("/api/elasticity").status_code == 200
    assert client.get("/api/customers/filters").status_code == 200
    customers = client.get("/api/customers", params={"limit": 5}).json()
    assert len(customers["items"]) == 5
    cid = customers["items"][0]["customer_id"]
    assert client.get(f"/api/customers/{cid}").status_code == 200

    assert client.post("/api/simulate/pricing", json={}).status_code == 200
    assert client.post("/api/simulate/pricing", json={"margin_pct": 0}).status_code == 422
    assert client.post("/api/simulate/targeting", json={}).status_code == 200
    assert client.post("/api/simulate/targeting", json={"min_churn": 2}).status_code == 422

    ins = client.get("/api/insights").json()
    assert ins["workspace"] == "demo" and ins["unavailable"] == {} and ins["warnings"] == []
    for key in ("forecast", "segmentation", "churn", "clv", "elasticity"):
        assert ins[key] is not None, key
    assert ins["forecast"]["per_series_metrics"] and ins["forecast"]["total_metrics"]
    assert isinstance(ins["forecast"]["best_model"], str) and ins["forecast"]["method"]
    assert ins["segmentation"]["segments"] and ins["segmentation"]["k"] >= 2
    assert ins["churn"]["best_model"] and ins["clv"]["best_model"]
    assert ins["elasticity"]["by_category"] and ins["data"]["kpis"]["total_revenue"] == BASELINE["kpis"]["total_revenue"]

    status = client.get("/api/assistant/status").json()
    assert "configured" in status and "api_key" not in status


# ---------------------------------------------------------------------------
# Upload intake + validation
# ---------------------------------------------------------------------------
def test_upload_rejects_bad_files(client):
    def up(name: str, data: bytes):
        return client.post("/api/workspaces/uploads", files={"file": (name, data, "application/octet-stream")})

    r = up("orders.txt", b"hello")
    assert r.status_code == 415 and "csv" in r.json()["detail"].lower()
    r = up("empty.csv", b"")
    assert r.status_code == 400 and "empty" in r.json()["detail"].lower()
    r = up("header_only.csv", b"Order ID,Order Date,Product,Quantity,Revenue\n")
    assert r.status_code == 400 and "no data" in r.json()["detail"].lower()
    r = up("dupe_header.csv", b"a,a\n1,2\n")
    assert r.status_code == 400 and "duplicate" in r.json()["detail"].lower()
    r = up("unnamed.csv", b"Order ID,,Product\n1,2,3\n")
    assert r.status_code == 400 and "header" in r.json()["detail"].lower()
    r = up("blank_header.csv", b"")
    assert r.status_code == 400


def test_upload_csv_introspection_and_xlsx_sheet_switching(client):
    csv_text, _ = _small_csv(weeks=4, customers=6)
    r = client.post("/api/workspaces/uploads", files={"file": ("my orders.csv", csv_text.encode("utf-8"), "text/csv")})
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["upload_id"].startswith("up_") and info["row_count"] > 0
    cols = {c["name"]: c["inferred_type"] for c in info["columns"]}
    assert cols["Order Date"] == "date" and cols["Quantity"] == "number" and cols["Revenue"] == "number"
    sug = info["suggested_mapping"]
    assert sug["invoice"] == "Order ID" and sug["invoice_date"] == "Order Date"
    assert sug["description"] == "Product" and sug["quantity"] == "Quantity"
    assert sug["revenue"] == "Revenue" or sug["price"] == "Revenue"
    assert info["canonical_fields"] and info["currencies"] and info["limits"]["max_upload_mb"] == 100
    # re-introspect from staging works without the original upload
    assert client.get(f"/api/workspaces/uploads/{info['upload_id']}").status_code == 200

    xbytes = _xlsx_bytes()
    r = client.post("/api/workspaces/uploads", files={"file": ("book.xlsx", xbytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200, r.text
    xinfo = r.json()
    assert xinfo["sheet_names"] == ["Read me", "Orders"] and xinfo["selected_sheet"] == "Read me"
    second = client.get(f"/api/workspaces/uploads/{xinfo['upload_id']}", params={"sheet_name": "Orders"})
    assert second.status_code == 200
    s2 = second.json()
    assert s2["selected_sheet"] == "Orders" and s2["row_count"] == 3
    assert {c["name"] for c in s2["columns"]} == {"Order ID", "Order Date", "Product", "Quantity", "Revenue", "Customer ID"}
    bad_sheet = client.get(f"/api/workspaces/uploads/{xinfo['upload_id']}", params={"sheet_name": "Missing"})
    assert bad_sheet.status_code == 400
    not_excel = client.get(f"/api/workspaces/uploads/{info['upload_id']}", params={"sheet_name": "Sheet2"})
    assert not_excel.status_code == 400
    for upload_id in (info["upload_id"], xinfo["upload_id"]):
        upload_mod.delete_staging(upload_id)


def test_upload_preview_and_create_validation_errors(client):
    csv_text, mapping = _small_csv(weeks=8, customers=8)
    r = client.post("/api/workspaces/uploads", files={"file": ("orders.csv", csv_text.encode("utf-8"), "text/csv")})
    upload_id = r.json()["upload_id"]

    # missing required mappings
    r = client.post(f"/api/workspaces/uploads/{upload_id}/preview", json={"mapping": {"invoice": "Order ID"}, "date_format": "auto"})
    assert r.status_code == 400
    errs = r.json()["errors"]
    for field in ("invoice_date", "description", "quantity", "price", "revenue"):
        assert field in errs

    # duplicate source column mapping
    dup = {**mapping, "country": "Product"}
    r = client.post(f"/api/workspaces/uploads/{upload_id}/preview", json={"mapping": dup})
    assert r.status_code == 400 and "description" in r.json()["errors"] and "country" in r.json()["errors"]

    # invalid config bound
    r = client.post(f"/api/workspaces/uploads/{upload_id}/preview", json={"mapping": mapping, "config": {"default_margin_pct": 200}})
    assert r.status_code == 400 and "default_margin_pct" in r.json()["errors"]

    # invalid date format
    r = client.post(f"/api/workspaces/uploads/{upload_id}/preview", json={"mapping": mapping, "date_format": "NOPE"})
    assert r.status_code == 400 and "date_format" in r.json()["errors"]

    # create rejects the same bad payloads without consuming the upload
    r = client.post("/api/workspaces", json={"upload_id": upload_id, "name": "Bad", "mapping": {"invoice": "Order ID"}})
    assert r.status_code == 400 and "errors" in r.json()
    r = client.post("/api/workspaces", json={"upload_id": upload_id, "name": "Bad", "mapping": mapping, "config": {"category_mode": "magic"}})
    assert r.status_code == 400 and "category_mode" in r.json()["errors"]
    r = client.post("/api/workspaces", json={"upload_id": upload_id, "name": "Bad", "mapping": {"invoice": "Nope", "invoice_date": "Order Date"}})
    assert r.status_code == 400 and "invoice" in r.json()["errors"]

    # ambiguous numeric dates without a chosen format
    # Every date is valid under both DMY and MDY, so auto-detection must refuse to guess.
    amb_rows = ["Order ID,Order Date,Product,Quantity,Revenue"]
    amb_rows += [f"A{i},0{i + 1}/0{i + 2}/2023,Mug,1,4.0" for i in range(1, 5)]
    r2 = client.post("/api/workspaces/uploads", files={"file": ("amb.csv", ("\n".join(amb_rows)).encode("utf-8"), "text/csv")})
    amb_id = r2.json()["upload_id"]
    r = client.post(f"/api/workspaces/uploads/{amb_id}/preview", json={"mapping": {"invoice": "Order ID", "invoice_date": "Order Date", "description": "Product", "quantity": "Quantity", "revenue": "Revenue"}})
    assert r.status_code == 400 and "invoice_date" in r.json()["errors"]
    upload_mod.delete_staging(amb_id)

    # valid preview
    r = client.post(f"/api/workspaces/uploads/{upload_id}/preview", json={"mapping": mapping, "config": {"currency": "USD"}, "date_format": "auto"})
    assert r.status_code == 200, r.text
    prev = r.json()
    assert prev["currency"] == "USD" and prev["currency_symbol"] == "$"
    assert prev["counts"]["rows_clean"] > 0 and prev["quality"]["rows_raw"] == len(csv_text.strip().splitlines()) - 1
    assert prev["quality"]["duplicates_removed"] == 1 and prev["quality"]["cancelled_removed"] == 1
    assert prev["quality"]["missing_customer_rows_clean"] == 0
    assert prev["module_availability"]["forecast"]["available"] is False  # 8 weeks only
    assert len(prev["preview_rows"]) > 0
    assert set(prev["windows"]) >= {"eff_outcome_months", "cutoff_date", "outcome_end"}
    upload_mod.delete_staging(upload_id)


def test_upload_xlsx_full_flow_creates_workspace(client, workspace_factory):
    r = client.post("/api/workspaces/uploads", files={"file": ("book.xlsx", _xlsx_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    upload_id = r.json()["upload_id"]
    mapping = {"invoice": "Order ID", "invoice_date": "Order Date", "description": "Product", "quantity": "Quantity",
               "revenue": "Revenue", "customer_id": "Customer ID"}
    created = client.post("/api/workspaces", json={
        "upload_id": upload_id, "name": "XLSX Flow", "mapping": mapping, "config": {"currency": "EUR"},
        "date_format": "auto", "sheet_name": "Orders",
    })
    assert created.status_code == 201, created.text
    body = created.json()
    ws_id = body["workspace"]["id"]
    job = wait_job(client, ws_id, body["job_id"])
    assert job["state"] == "succeeded", job
    detail = client.get(f"/api/workspaces/{ws_id}").json()
    assert detail["name"] == "XLSX Flow" and detail["source"]["ext"] == ".xlsx" and detail["source"]["sheet"] == "Orders"
    assert detail["config"]["currency"] == "EUR" and detail["config"]["currency_symbol"] == "€"
    assert detail["source"]["price_source"] == "derived_from_line_revenue"
    assert detail["source"]["customer_id_mode"] == "numeric"
    assert detail["active_version"] == "v1" and detail["active_job_id"] is None
    assert detail["state"] in ("ready", "ready_with_warnings")
    # the staged original (possibly holding unmapped columns) is removed after creation
    assert not (ws.STAGING_ROOT / upload_id).exists()
    assert detail["mapping_summary"] and any(row["field"] == "invoice" and row["column"] == "Order ID" for row in detail["mapping_summary"])
    assert client.delete(f"/api/workspaces/{ws_id}").status_code == 204


# ---------------------------------------------------------------------------
# Uploaded small workspace: isolation, currency, unavailable states, failure handling
# ---------------------------------------------------------------------------
def test_small_upload_isolation_unavailable_modules_and_exports(client, workspace_factory):
    csv_text, mapping = _small_csv()
    ws_id, job, detail = workspace_factory["upload_csv"](
        csv_text, mapping=mapping, config={"currency": "USD", "default_margin_pct": 42, "default_horizon_weeks": 6}, name="Small Shop",
    )
    assert job["state"] == "succeeded", job
    assert detail["id"] == ws_id and detail["name"] == "Small Shop"
    assert detail["kind"] == "uploaded" and detail["readonly"] is False and detail["active_version"] == "v1"
    assert detail["state"] == "ready_with_warnings"
    assert detail["source"]["filename"] == "orders.csv" and detail["source"]["ext"] == ".csv"
    assert detail["source"]["price_source"] == "derived_from_line_revenue"
    assert detail["source"]["customer_id_mode"] == "surrogate"
    assert detail["counts"]["rows_clean"] > 0 and detail["windows"]["eff_outcome_months"] == 6
    assert detail["needs_rerun"] is False and detail["active_job_id"] is None and detail["last_error"] is None
    assert detail["categories_mode"] == "mapped"
    assert sorted(detail["categories"]) == ["Home", "Kitchen"]

    mods = detail["modules_summary"]
    assert mods["overview"] is True and mods["forecast"] is False and mods["churn_clv"] is False and mods["targeting"] is False
    assert mods["segments"] is False  # fewer than 100 identified customers

    # Workspace-scoped data + explicit currency, isolated from the demo default
    ov = client.get("/api/overview", params={"workspace": ws_id}).json()
    assert ov["workspace"] == ws_id and ov["version"] == "v1"
    assert ov["kpis"]["total_revenue"] != BASELINE["kpis"]["total_revenue"]
    assert 0 < ov["kpis"]["total_revenue"] < 100000
    # Default (no workspace param) is still the demo workspace
    assert client.get("/api/overview").json()["workspace"] == "demo"
    health = client.get("/api/health", params={"workspace": ws_id}).json()
    assert health["workspace"] == ws_id and health["state"] == "ready_with_warnings" and health["modules"]["forecast"] is False

    # Unavailable module 409 contract
    for endpoint in ("/api/forecast", "/api/segments", "/api/churn-clv", "/api/elasticity"):
        r = client.get(endpoint, params={"workspace": ws_id})
        assert r.status_code == 409, (endpoint, r.text)
        body = r.json()
        assert body["workspace"] == ws_id and body["module"] in ("forecast", "segments", "churn_clv", "elasticity")
        assert body["reason"] and body["detail"] == body["reason"]
    r = client.post("/api/simulate/pricing", params={"workspace": ws_id}, json={})
    assert r.status_code == 409 and r.json()["module"] == "elasticity"
    r = client.post("/api/simulate/targeting", params={"workspace": ws_id}, json={})
    assert r.status_code == 409 and r.json()["module"] == "churn_clv"
    assert client.get("/api/customers", params={"workspace": ws_id}).status_code == 409

    # Insights: unavailable sections are null with a keyed reason map
    ins = client.get("/api/insights", params={"workspace": ws_id}).json()
    assert ins["workspace"] == ws_id and ins["version"] == "v1"
    for key in ("forecast", "segmentation", "churn", "clv", "elasticity"):
        assert ins[key] is None, key
    assert set(ins["unavailable"]) == {"forecast", "segments", "churn_clv", "elasticity", "targeting"}
    assert ins["unavailable"]["segments"]["reason"] and ins["unavailable"]["segments"]["label"]
    assert ins["data"]["kpis"]["total_revenue"] == ov["kpis"]["total_revenue"]
    assert ins["warnings"]

    # Exports for unavailable modules return the same 409 contract
    for name in ("forecast.csv", "segments.csv", "customers.csv", "targets.csv"):
        r = client.get(f"/api/workspaces/{ws_id}/exports/{name}")
        assert r.status_code == 409, (name, r.text)
        assert r.json()["module"] in ("forecast", "segments", "churn_clv")
    r = client.post(f"/api/workspaces/{ws_id}/exports/scenario", json={"type": "pricing", "inputs": {}})
    assert r.status_code == 409 and r.json()["module"] == "elasticity"
    assert client.get(f"/api/workspaces/{ws_id}/exports/unknown.csv").status_code == 404
    # PDF report still works with partial modules
    pdf = client.get(f"/api/workspaces/{ws_id}/report.pdf")
    assert pdf.status_code == 200 and len(pdf.content) > 500
    assert pdf.headers["content-type"].startswith("application/pdf") or "X-Report-Format" in pdf.headers
    assert "attachment" in pdf.headers["content-disposition"]


def test_failed_rerun_keeps_previous_ready_version(client, workspace_factory):
    csv_text, mapping = _small_csv(weeks=10, customers=12)
    ws_id, job, detail = workspace_factory["upload_csv"](csv_text, mapping=mapping, name="Keep Previous")
    assert detail["active_version"] == "v1" and detail["state"] == "ready_with_warnings"
    ok_overview = client.get("/api/overview", params={"workspace": ws_id}).json()

    # Corrupt the stored order lines so the next run fails during preparation.
    _write_empty_source(ws_id)
    r = client.post(f"/api/workspaces/{ws_id}/run", json={})
    assert r.status_code == 200, r.text
    failed = wait_job(client, ws_id, r.json()["job_id"])
    assert failed["state"] == "failed", failed
    assert failed["error"] and "Traceback" not in failed["error"]

    after = client.get(f"/api/workspaces/{ws_id}").json()
    assert after["active_version"] == "v1" and after["latest_version"] == "v1"
    assert after["state"] == "ready_with_warnings"  # reverted to computed ready state
    assert after["last_error"] == failed["error"]
    assert after["active_job_id"] is None
    assert after["last_failed_job_id"] == failed["id"]
    # previous artifacts remain served
    assert client.get("/api/overview", params={"workspace": ws_id}).json()["kpis"] == ok_overview["kpis"]
    # job is recorded in the list
    jobs = client.get(f"/api/workspaces/{ws_id}/jobs").json()["items"]
    assert jobs[0]["id"] == failed["id"] and jobs[0]["state"] == "failed"
    assert client.delete(f"/api/workspaces/{ws_id}").status_code == 204


def test_failed_first_run_marks_workspace_failed_and_not_ready(client):
    rec = _new_record(name="Doomed workspace")
    ws_id = rec["id"]
    _write_empty_source(ws_id)
    r = client.post(f"/api/workspaces/{ws_id}/run", json={})
    assert r.status_code == 200, r.text
    job = wait_job(client, ws_id, r.json()["job_id"])
    assert job["state"] == "failed" and job["error"]
    after = client.get(f"/api/workspaces/{ws_id}").json()
    assert after["state"] == "failed" and after["active_version"] is None and after["last_error"] == job["error"]
    for endpoint in ("/api/overview", "/api/insights", "/api/forecast"):
        resp = client.get(endpoint, params={"workspace": ws_id})
        assert resp.status_code == 409, (endpoint, resp.text)
        body = resp.json()
        assert body["workspace"] == ws_id and body["state"] == "failed" and body["reason"]
    assert client.delete(f"/api/workspaces/{ws_id}").status_code == 204


def test_active_job_conflicts_and_restart_recovery(client, workspace_factory):
    csv_text, mapping = _small_csv(weeks=8, customers=8)
    rec = _new_record(name="Busy workspace")
    ws_id = rec["id"]
    _write_empty_source(ws_id)
    stale = ws.STAGING_ROOT / "up_111111111111"
    stale.mkdir(parents=True, exist_ok=True)
    (stale / "meta.json").write_text("{}", encoding="utf-8")
    old = time.time() - 48 * 3600
    os.utime(stale / "meta.json", (old, old))
    os.utime(stale, (old, old))  # cleanup_staging ages directories by their own mtime

    # Simulate a job left queued/running by a previous server process.
    job = job_mod.create_job(ws_id, "v1")
    meta = ws.load_workspace(ws_id)
    meta.update({"state": "running", "active_job_id": job["id"], "last_job_id": job["id"]})
    ws.save_workspace(meta)

    # While a job is active: one job per workspace, no settings changes, no deletes.
    r = client.post(f"/api/workspaces/{ws_id}/run", json={})
    assert r.status_code == 409 and "already running" in r.json()["detail"].lower()
    r = client.patch(f"/api/workspaces/{ws_id}", json={"name": "Nope"})
    assert r.status_code == 409
    assert client.delete(f"/api/workspaces/{ws_id}").status_code == 409

    info = job_mod.startup_recovery()
    assert job["id"] in info["failed_jobs"]
    assert "up_111111111111" in info["staging_removed"]
    assert not stale.exists()

    j = client.get(f"/api/workspaces/{ws_id}/jobs/{job['id']}").json()
    assert j["state"] == "failed" and "restart" in j["error"].lower()
    after = client.get(f"/api/workspaces/{ws_id}").json()
    assert after["state"] == "failed" and after["active_job_id"] is None and after["last_error"] == j["error"]

    # Recovery released the lock: the workspace can be deleted again.
    assert client.delete(f"/api/workspaces/{ws_id}").status_code == 204


# ---------------------------------------------------------------------------
# Grocery sample: full module set, run versioning, exports, settings
# ---------------------------------------------------------------------------
def test_grocery_sample_full_modules_and_insights(client, grocery):
    ws_id, detail = grocery
    assert detail["name"] == "Northside Grocer (synthetic)" and detail["kind"] == "sample"
    assert detail["state"] == "ready" and detail["active_version"] == "v1"
    assert detail["source"]["sample_id"] == "grocery-growth"
    assert all(detail["modules_summary"][k] for k in ws.CONDITIONAL_MODULES)
    assert detail["needs_rerun"] is False and detail["warnings"] == []
    assert detail["windows"]["eff_outcome_months"] == 12 and detail["windows"]["window_basis"] == "configured"
    assert detail["trained_at"] and detail["active_job_id"] is None and detail["last_error"] is None
    assert detail["config"]["currency"] == "GBP"

    for endpoint in ("/api/overview", "/api/forecast", "/api/segments", "/api/churn-clv", "/api/elasticity", "/api/customers/filters"):
        r = client.get(endpoint, params={"workspace": ws_id})
        assert r.status_code == 200, (endpoint, r.text)
    fc = client.get("/api/forecast", params={"workspace": ws_id}).json()
    assert fc["workspace"] == ws_id and fc["future_horizon_weeks"] == detail["config"]["forecast_horizon_weeks"]
    assert detail["config"]["forecast_horizon_weeks"] == 8
    seg = client.get("/api/segments", params={"workspace": ws_id}).json()
    assert seg["k"] >= 2 and len(seg["segments"]) == seg["k"]
    cc = client.get("/api/churn-clv", params={"workspace": ws_id}).json()
    assert cc["churn"]["best_model"] and cc["clv"]["best_model"]

    ins = client.get("/api/insights", params={"workspace": ws_id}).json()
    assert ins["unavailable"] == {} and ins["warnings"] == []
    assert ins["forecast"]["method"] and ins["forecast"]["target"]
    assert "Total" in ins["forecast"]["per_series_metrics"]
    assert ins["clv"]["method"] and isinstance(ins["elasticity"]["excluded_categories"], list)
    assert ins["churn"] is not None and ins["clv"] is not None
    # demo remains unchanged while grocery is in use
    assert client.get("/api/overview").json()["kpis"]["total_revenue"] == BASELINE["kpis"]["total_revenue"]


def test_grocery_exports_csv_and_pdf(client, grocery):
    ws_id, _ = grocery

    r = client.get(f"/api/workspaces/{ws_id}/exports/forecast.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert rows[0] == ["series", "week", "kind", "actual", "point", "p10", "p90"]
    kinds = {row[2] for row in rows[1:]}
    assert {"history", "backtest", "forecast"} <= kinds
    assert any(row[0] == "Total" for row in rows[1:])
    total_rows = [row for row in rows[1:] if row[0] == "Total"]
    assert len([x for x in total_rows if x[2] == "forecast"]) == 8  # configured horizon
    fc = client.get("/api/forecast", params={"workspace": ws_id}).json()
    assert len(fc["series"]["Total"]["future"]) == 8

    r = client.get(f"/api/workspaces/{ws_id}/exports/forecast.csv", params={"series": "Bakery"})
    assert r.status_code == 200
    bakery_rows = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))[1:]
    assert bakery_rows and all(row[0] == "Bakery" for row in bakery_rows)
    assert client.get(f"/api/workspaces/{ws_id}/exports/forecast.csv", params={"series": "Nope"}).status_code == 404

    r = client.get(f"/api/workspaces/{ws_id}/exports/segments.csv")
    assert r.status_code == 200
    seg_rows = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert seg_rows[0][:5] == ["record_type", "cluster_name", "customer_id", "segment", "description"]
    assert any(row[0] == "summary" for row in seg_rows[1:]) and any(row[0] == "customer" for row in seg_rows[1:])

    r = client.get(f"/api/workspaces/{ws_id}/exports/customers.csv", params={"limit": 1})
    assert r.status_code == 200
    cust_rows = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert cust_rows[0][:4] == ["customer_id", "segment", "risk_band", "churn_prob"]
    assert len(cust_rows) > 50
    all_customers = len(cust_rows) - 1
    # filters actually narrow the export
    r = client.get(f"/api/workspaces/{ws_id}/exports/customers.csv", params={"risk_band": "Critical"})
    filtered = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))[1:]
    assert len(filtered) <= all_customers and all(row[2] == "Critical" for row in filtered)
    assert client.get(f"/api/workspaces/{ws_id}/exports/customers.csv", params={"sort": "bogus"}).status_code == 400

    r = client.get(f"/api/workspaces/{ws_id}/exports/targets.csv")
    assert r.status_code == 200
    target_rows = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))[1:]
    assert target_rows and all(row[9] == "yes" for row in target_rows)

    # Scenario exports: POST body (what the UI uses) and GET query variant.
    r = client.post(f"/api/workspaces/{ws_id}/exports/scenario", json={"type": "pricing", "inputs": {"discounts": {"Bakery": 10}, "margin_pct": 40, "horizon_weeks": 4}})
    assert r.status_code == 200, r.text
    txt = r.text.lstrip("\ufeff")
    assert "Northside Grocer (synthetic)" in txt and "currency GBP" in txt
    assert "[inputs]" in txt and "[category_results]" in txt and "Bakery" in txt
    assert "attachment" in r.headers["content-disposition"] and "pricing-scenario.csv" in r.headers["content-disposition"]
    assert client.post(f"/api/workspaces/{ws_id}/exports/scenario", json={"type": "pricing", "inputs": {"discounts": {"NotACategory": 5}}}).status_code == 400
    assert client.post(f"/api/workspaces/{ws_id}/exports/scenario", json={"type": "pricing", "inputs": {"margin_pct": 0}}).status_code == 400

    r = client.post(f"/api/workspaces/{ws_id}/exports/scenario", json={"type": "targeting", "inputs": {"min_churn": 0.6, "contact_cost": 1.0, "offer_discount_pct": 10}})
    assert r.status_code == 200, r.text
    ttxt = r.text.lstrip("\ufeff")
    assert "targeting scenario" in ttxt.lower() and "Northside Grocer (synthetic)" in ttxt
    r = client.get(f"/api/workspaces/{ws_id}/exports/scenario.csv", params={"type": "pricing"})
    assert r.status_code == 200 and "[inputs]" in r.text

    # PDF management report
    r = client.get(f"/api/workspaces/{ws_id}/report.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content[:5] == b"%PDF-"
    assert "summary" in r.headers["content-disposition"] and "attachment" in r.headers["content-disposition"]
    inline = client.get(f"/api/workspaces/{ws_id}/report.pdf", params={"download": "false"})
    assert inline.status_code == 200 and "inline" in inline.headers["content-disposition"]


def test_patch_settings_needs_rerun_and_rerun_publishes_v2(client, grocery):
    ws_id, _ = grocery
    # Validation error contract
    r = client.patch(f"/api/workspaces/{ws_id}", json={"default_margin_pct": 150})
    assert r.status_code == 400 and "default_margin_pct" in r.json()["errors"]
    r = client.patch(f"/api/workspaces/{ws_id}", json={"name": "   "})
    assert r.status_code == 400 and "name" in r.json()["errors"]
    r = client.patch(f"/api/workspaces/{ws_id}", json={"config": {"bogus_key": 1}})
    assert r.status_code == 400 and "bogus_key" in r.json()["errors"]

    # Display-only change: no rerun needed.
    r = client.patch(f"/api/workspaces/{ws_id}", json={"name": "Northside Grocer", "default_horizon_weeks": 6})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["name"] == "Northside Grocer" and d["config"]["default_horizon_weeks"] == 6.0
    assert d["needs_rerun"] is False and d["active_version"] == "v1"
    sim = client.post("/api/simulate/pricing", params={"workspace": ws_id}, json={}).json()
    assert sim["inputs"]["horizon_weeks"] == 6.0  # new simulator default, still v1 artifacts

    # Training-affecting change: flagged until rerun, old version still served in the meantime.
    r = client.patch(f"/api/workspaces/{ws_id}", json={"currency": "USD", "outcome_months": 6, "forecast_horizon_weeks": 6})
    assert r.status_code == 200
    d = r.json()
    assert d["needs_rerun"] is True and d["config"]["currency_symbol"] == "$"
    assert d["active_version"] == "v1"
    assert client.get("/api/forecast", params={"workspace": ws_id}).json()["future_horizon_weeks"] == 8  # still v1
    assert client.get("/api/overview", params={"workspace": ws_id}).json()["kpis"]["total_revenue"] > 0

    # Rerun → v2 published atomically; caches reflect the new version.
    r = client.post(f"/api/workspaces/{ws_id}/run", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["workspace"]["state"] in ("queued", "running") and body["workspace"]["active_job_id"] == body["job_id"]
    job = wait_job(client, ws_id, body["job_id"])
    assert job["state"] == "succeeded", job
    d = client.get(f"/api/workspaces/{ws_id}").json()
    assert d["active_version"] == "v2" and d["latest_version"] == "v2" and d["needs_rerun"] is False
    assert d["last_error"] is None and d["active_job_id"] is None and d["state"] in ("ready", "ready_with_warnings")
    assert d["windows"]["eff_outcome_months"] == 6 and d["windows"]["window_basis"] == "configured"
    assert d["trained_config"]["currency"] == "USD" and d["trained_config"]["forecast_horizon_weeks"] == 6
    fc2 = client.get("/api/forecast", params={"workspace": ws_id}).json()
    assert fc2["version"] == "v2" and fc2["future_horizon_weeks"] == 6 and len(fc2["series"]["Total"]["future"]) == 6
    ov2 = client.get("/api/overview", params={"workspace": ws_id}).json()
    assert ov2["version"] == "v2"
    assert client.get(f"/api/workspaces/{ws_id}/report.pdf").content[:5] == b"%PDF-"
    # Only the active version and one previous version are kept.
    versions = sorted(p.name for p in (ws.workspace_dir(ws_id) / "versions").iterdir() if p.is_dir())
    assert "v2" in versions and len(versions) <= 2
    # restore GBP name for any later test ordering assumptions (not required, keeps state clean)
    r = client.patch(f"/api/workspaces/{ws_id}", json={"currency": "GBP", "outcome_months": 12, "forecast_horizon_weeks": 8})
    assert r.status_code == 200 and r.json()["needs_rerun"] is True


# ---------------------------------------------------------------------------
# Kiosk sample (no customers): graceful module limits
# ---------------------------------------------------------------------------
def test_kiosk_sample_without_customers(client, kiosk):
    ws_id, detail = kiosk
    assert detail["kind"] == "sample" and detail["state"] == "ready_with_warnings"
    assert detail["active_version"] == "v1" and detail["counts"]["customers"] == 0
    mods = detail["modules_summary"]
    assert mods["overview"] is True and mods["forecast"] is True and mods["elasticity"] is True
    for key in ("segments", "churn_clv", "targeting"):
        assert mods[key] is False
    assert detail["warnings"] and any("customer" in w.lower() for w in detail["warnings"])

    assert client.get("/api/overview", params={"workspace": ws_id}).status_code == 200
    fc = client.get("/api/forecast", params={"workspace": ws_id})
    assert fc.status_code == 200 and fc.json()["workspace"] == ws_id
    assert client.get("/api/elasticity", params={"workspace": ws_id}).status_code == 200
    for endpoint, module in (("/api/segments", "segments"), ("/api/churn-clv", "churn_clv"), ("/api/customers", "churn_clv")):
        r = client.get(endpoint, params={"workspace": ws_id})
        assert r.status_code == 409, (endpoint, r.text)
        assert r.json()["module"] == module and r.json()["workspace"] == ws_id and r.json()["reason"]
    for endpoint in ("/api/customers/filters",):
        r = client.get(endpoint, params={"workspace": ws_id})
        assert r.status_code == 409
    for payload in ({}, {"discounts": {"Hot Drinks": 5}}):
        r = client.post("/api/simulate/pricing", params={"workspace": ws_id}, json=payload)
        assert r.status_code == 200, r.text
        assert r.json()["workspace"] == ws_id
    r = client.post("/api/simulate/targeting", params={"workspace": ws_id}, json={})
    assert r.status_code == 409 and r.json()["module"] == "churn_clv"

    ins = client.get("/api/insights", params={"workspace": ws_id}).json()
    assert ins["forecast"] is not None and ins["elasticity"] is not None
    assert ins["segmentation"] is None and ins["churn"] is None and ins["clv"] is None
    assert set(ins["unavailable"]) == {"segments", "churn_clv", "targeting"}
    assert ins["unavailable"]["segments"]["reason"]
    assert ins["unavailable"]["targeting"]["label"]

    # Only modules that exist can be exported; PDF still works.
    assert client.get(f"/api/workspaces/{ws_id}/exports/forecast.csv").status_code == 200
    for name in ("segments.csv", "customers.csv", "targets.csv"):
        r = client.get(f"/api/workspaces/{ws_id}/exports/{name}")
        assert r.status_code == 409 and r.json()["module"] in ("segments", "churn_clv")
    assert client.post(f"/api/workspaces/{ws_id}/exports/scenario", json={"type": "pricing", "inputs": {}}).status_code == 200
    assert client.post(f"/api/workspaces/{ws_id}/exports/scenario", json={"type": "targeting", "inputs": {}}).status_code == 409
    pdf = client.get(f"/api/workspaces/{ws_id}/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    health = client.get("/api/health", params={"workspace": ws_id}).json()
    assert health["status"] == "ok" and health["state"] == "ready_with_warnings"

    # workspace-scoped assistant status exposes module availability for the active workspace
    st = client.get("/api/assistant/status", params={"workspace": ws_id}).json()
    assert st["workspace"]["id"] == ws_id and st["workspace"]["modules"]["segments"] is False
    assert "api_key" not in st


# ---------------------------------------------------------------------------
# Assistant scoping with a mocked provider
# ---------------------------------------------------------------------------
def test_assistant_chat_is_scoped_to_the_selected_workspace(client, grocery, kiosk, monkeypatch):
    g_id, g_detail = grocery
    k_id, k_detail = kiosk
    captured: list[tuple[str, str]] = []

    monkeypatch.setattr(assistant_mod, "resolve_config", lambda: {
        "configured": True, "provider": "openai", "label": "OpenAI", "model": "mock-model",
        "api_key": "test", "base_url": "", "reason": None, "config_file": ".env",
    })

    def fake_call(cfg, system, messages):  # noqa: ARG001
        captured.append((system, messages[-1]["content"]))
        return "mocked answer"

    monkeypatch.setattr(assistant_mod, "_call_provider", fake_call)

    def ask(workspace: str, question: str = "What are the top risks?"):
        payload = {"messages": [{"role": "user", "content": question}], "page": "/overview", "workspace": workspace}
        return client.post("/api/assistant/chat", json=payload)

    g_now = client.get(f"/api/workspaces/{g_id}").json()
    g_version = g_now["active_version"]
    r = ask(g_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reply"] == "mocked answer" and body["workspace"] == g_id and body["version"] == g_version
    g_prompt = captured[-1][0]
    assert g_now["name"] in g_prompt and g_id in g_prompt
    assert g_now["source"]["dataset_label"] in g_prompt
    assert "Platform 9" not in g_prompt and "Coffee Kiosk" not in g_prompt
    assert "UCI Online Retail II" not in g_prompt
    assert "GBP" in g_prompt and "synthetic" in g_prompt.lower()

    r = ask(k_id)
    assert r.status_code == 200, r.text
    k_prompt = captured[-1][0]
    assert "Platform 9" in k_prompt and "Northside Grocer" not in k_prompt
    assert "not available" in k_prompt.lower() or "unavailable" in k_prompt.lower()
    assert k_prompt != g_prompt

    r = client.post("/api/assistant/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 200
    demo_prompt = captured[-1][0]
    assert "UCI Online Retail II" in demo_prompt and "Platform 9" not in demo_prompt
    assert demo_prompt != g_prompt and demo_prompt != k_prompt

    # Unknown workspace never falls back to demo; empty messages are rejected by validation.
    calls_before = len(captured)
    assert ask("ws_0000000000").status_code == 404
    r = client.post("/api/assistant/chat", json={"messages": [], "workspace": g_id})
    assert r.status_code == 422
    assert len(captured) == calls_before  # rejected requests never reach the provider
    # The demo prompt contains only the latest turn, not another workspace's question.
    assert captured[-1][1] == "hi"
    assert "Platform 9" not in captured[-1][0] and "Northside" not in captured[-1][0]


def test_assistant_chat_errors_when_unconfigured(client, monkeypatch):
    monkeypatch.setattr(assistant_mod, "resolve_config", lambda: {
        "configured": False, "provider": "auto", "label": "AI model", "model": None,
        "base_url": None, "reason": "AI_API_KEY is empty.", "config_file": ".env",
    })
    r = client.post("/api/assistant/chat", json={"messages": [{"role": "user", "content": "hello"}]})
    assert r.status_code == 503 and "AI_API_KEY" in r.json()["detail"]
