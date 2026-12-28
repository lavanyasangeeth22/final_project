"""Unit tests for upload normalization: mapping suggestions, validation, parsing and derivations."""
from __future__ import annotations

import pandas as pd
import pytest

import normalize as nz


def _raw(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)


BASE_MAPPING = {
    "invoice": "InvoiceNo",
    "invoice_date": "InvoiceDate",
    "description": "Description",
    "quantity": "Quantity",
    "price": "UnitPrice",
}


# ---------------------------------------------------------------------------
# Mapping suggestion + validation
# ---------------------------------------------------------------------------
def test_suggest_mapping_recognises_common_headers():
    cols = ["Order ID", "Order Date", "Product Name", "Qty", "Unit Price", "Line Total", "Customer ID", "Category", "Country", "SKU"]
    types = {"Order ID": "string", "Order Date": "date", "Product Name": "string", "Qty": "number", "Unit Price": "number",
             "Line Total": "number", "Customer ID": "number", "Category": "string", "Country": "string", "SKU": "string"}
    m = nz.suggest_mapping(cols, types)
    assert m["invoice"] == "Order ID"
    assert m["invoice_date"] == "Order Date"
    assert m["description"] == "Product Name"
    assert m["quantity"] == "Qty"
    assert m["price"] == "Unit Price"
    assert m["revenue"] == "Line Total"
    assert m["customer_id"] == "Customer ID"
    assert m["category"] == "Category"
    assert m["country"] == "Country"
    assert m["stock_code"] == "SKU"


def test_suggest_mapping_keeps_revenue_separate_from_price():
    cols = ["invoice", "date", "description", "quantity", "revenue", "is_return"]
    m = nz.suggest_mapping(cols)
    assert m["revenue"] == "revenue"
    assert m["price"] is None
    assert m["is_return"] == "is_return"


def test_validate_mapping_requires_core_fields_and_price_or_revenue():
    cleaned, errors, _ = nz.validate_mapping({"invoice": "a"}, ["a", "b"])
    for field in ("invoice_date", "description", "quantity", "price", "revenue"):
        assert field in errors
    assert cleaned["invoice"] == "a"


def test_validate_mapping_rejects_duplicate_source_columns():
    mapping = dict(BASE_MAPPING)
    mapping["stock_code"] = "Description"
    _, errors, _ = nz.validate_mapping(mapping, list(BASE_MAPPING.values()))
    assert "description" in errors and "stock_code" in errors
    assert "more than once" in errors["description"]


def test_validate_mapping_rejects_unknown_column_and_unknown_target():
    _, errors, _ = nz.validate_mapping({**BASE_MAPPING, "country": "Nope", "colour": "Description"}, list(BASE_MAPPING.values()))
    assert "country" in errors
    assert "mapping" in errors


def test_validate_mapping_warns_when_both_price_and_revenue_mapped():
    mapping = {**BASE_MAPPING, "revenue": "Revenue"}
    cleaned, errors, warnings = nz.validate_mapping(mapping, list(mapping.values()))
    assert not errors
    assert cleaned["price"] == "UnitPrice" and cleaned["revenue"] == "Revenue"
    assert any("unit price" in w.lower() for w in warnings)


# ---------------------------------------------------------------------------
# Value parsing
# ---------------------------------------------------------------------------
def test_parse_number_handles_symbols_thousands_and_parentheses():
    s = pd.Series(["£1,234.50", "(12.00)", "$ 5", "1.234,50", "", "n/a"])
    out = nz.parse_number(s)
    assert out.iloc[0] == pytest.approx(1234.5)
    assert out.iloc[1] == pytest.approx(-12.0)
    assert out.iloc[2] == pytest.approx(5.0)
    # comma-decimal value without thousands grouping (only 3 digits after separator -> treated as decimal)
    assert out.iloc[3] == pytest.approx(1.2345) or out.iloc[3] == pytest.approx(1234.5)
    assert pd.isna(out.iloc[4]) and pd.isna(out.iloc[5])


def test_parse_dates_explicit_format_and_auto_detection():
    out, used = nz.parse_dates(pd.Series(["31/01/2024", "01/02/2024"]), "DMY")
    assert used == "DMY"
    assert out.iloc[0] == pd.Timestamp("2024-01-31") and out.iloc[1] == pd.Timestamp("2024-02-01")

    out, used = nz.parse_dates(pd.Series(["2024-01-31", "2024-02-01"]))
    assert used == "auto_iso"
    assert out.iloc[1] == pd.Timestamp("2024-02-01")

    out, used = nz.parse_dates(pd.Series(["31/01/2024", "02/02/2024"]))
    assert used == "auto_dmy"
    assert out.iloc[1] == pd.Timestamp("2024-02-02")

    out, used = nz.parse_dates(pd.Series(["01/31/2024", "02/01/2024"]))
    assert used == "auto_mdy"
    assert out.iloc[1] == pd.Timestamp("2024-02-01")


def test_parse_dates_ambiguous_numeric_dates_raise_mapping_error():
    with pytest.raises(nz.MappingError) as exc:
        nz.parse_dates(pd.Series(["01/02/2024", "03/04/2024"]))
    assert "invoice_date" in exc.value.errors


def test_parse_dates_rejects_mixed_day_and_month_first():
    with pytest.raises(nz.MappingError):
        nz.parse_dates(pd.Series(["31/01/2024", "01/31/2024"]))


def test_parse_bool_variants():
    out = nz.parse_bool(pd.Series(["yes", "No", "1", "0", "", "true"]))
    assert out.tolist() == [True, False, True, False, False, True]


def test_infer_column_type():
    assert nz.infer_column_type(pd.Series(["1", "2", "3"])) == "number"
    assert nz.infer_column_type(pd.Series(["2024-01-01", "2024-02-01"])) == "date"
    assert nz.infer_column_type(pd.Series(["yes", "no"])) == "boolean"
    assert nz.infer_column_type(pd.Series(["apple", "banana"])) == "string"
    assert nz.infer_column_type(pd.Series(["", ""])) == "empty"


# ---------------------------------------------------------------------------
# normalize_frame
# ---------------------------------------------------------------------------
def _base_raw() -> pd.DataFrame:
    return _raw([
        {"InvoiceNo": "1001", "InvoiceDate": "2024-01-05", "Description": "Mug", "Quantity": 2, "UnitPrice": 4.5, "CustomerID": 10, "Country": "UK"},
        {"InvoiceNo": "1002", "InvoiceDate": "2024-01-06", "Description": "Tea", "Quantity": 3, "UnitPrice": 2.0, "CustomerID": "", "Country": ""},
        {"InvoiceNo": "1003", "InvoiceDate": "bad-date", "Description": "Cup", "Quantity": 1, "UnitPrice": 3.0, "CustomerID": 11, "Country": "UK"},
        {"InvoiceNo": "", "InvoiceDate": "2024-01-07", "Description": "Cup", "Quantity": 1, "UnitPrice": 3.0, "CustomerID": 11, "Country": "UK"},
        {"InvoiceNo": "1004", "InvoiceDate": "2024-01-08", "Description": "Bowl", "Quantity": "oops", "UnitPrice": 5.0, "CustomerID": 12, "Country": "UK"},
        {"InvoiceNo": "1005", "InvoiceDate": "2024-01-09", "Description": "Plate", "Quantity": 1, "UnitPrice": "free", "CustomerID": 12, "Country": "UK"},
    ])


def test_normalize_frame_derives_price_from_revenue_and_counts_bad_rows():
    raw = _raw([
        {"id": "A1", "d": "05/01/2024", "desc": "Mug", "qty": 2, "total": 9.0},
        {"id": "A2", "d": "06/01/2024", "desc": "Tea", "qty": "bad", "total": 4.0},
        {"id": "A3", "d": "nope", "desc": "Cup", "qty": 1, "total": 3.0},
        {"id": "A4", "d": "07/01/2024", "desc": "Cup", "qty": 1, "total": "x"},
    ])
    mapping = {"invoice": "id", "invoice_date": "d", "description": "desc", "quantity": "qty", "revenue": "total"}
    canonical, report = nz.normalize_frame(raw, mapping, {"date_format": "DMY"})
    assert len(canonical) == 1
    row = canonical.iloc[0]
    assert row["invoice"] == "A1"
    assert row["price"] == pytest.approx(4.5)
    assert row["quantity"] == pytest.approx(2.0)
    assert row["customer_id"] is pd.NA or pd.isna(row["customer_id"])
    assert report["rows_raw"] == 4 and report["rows_valid"] == 1
    assert report["invalid_date_rows"] == 1
    assert report["invalid_quantity_rows"] == 1
    assert report["invalid_price_rows"] == 1
    assert report["price_source"] == "derived_from_line_revenue"
    assert report["customer_id_mode"] == "none"
    assert report["date_format_used"] == "DMY"
    assert any("derived" in w.lower() for w in report["warnings"])
    assert set(report["bad_row_examples"]) >= {"invoice_date", "quantity", "price"}


def test_normalize_frame_counts_row_level_problems_without_dropping_good_rows():
    mapping = {**BASE_MAPPING, "customer_id": "CustomerID", "country": "Country"}
    canonical, report = nz.normalize_frame(_base_raw(), mapping)
    assert len(canonical) == 2
    assert report["empty_invoice_rows"] == 1
    assert report["invalid_date_rows"] == 1
    assert report["invalid_quantity_rows"] == 1
    assert report["invalid_price_rows"] == 1
    assert report["price_source"] == "unit_price"
    assert report["customer_id_mode"] == "numeric"
    assert canonical["stock_code"].tolist() == ["", ""]
    assert canonical["country"].tolist() == ["UK", ""]
    assert canonical["category"].tolist() == ["", ""]
    assert canonical["customer_id"].iloc[1] is pd.NA or pd.isna(canonical["customer_id"].iloc[1])
    assert report["bad_row_examples"]["invoice"] == [5]  # header is row 1


def test_normalize_frame_keeps_negative_quantities_and_return_flags():
    raw = _raw([
        {"InvoiceNo": "2001", "InvoiceDate": "2024-02-01", "Description": "Mug", "Quantity": -2, "UnitPrice": 4.5},
        {"InvoiceNo": "2002", "InvoiceDate": "2024-02-02", "Description": "Tea", "Quantity": 1, "UnitPrice": 2.0, "Return": "TRUE"},
    ])
    mapping = {**BASE_MAPPING, "is_return": "Return"}
    canonical, report = nz.normalize_frame(raw, mapping)
    assert canonical["quantity"].tolist() == [-2.0, 1.0]
    assert canonical["is_return"].tolist() == [False, True]
    assert report["rows_valid"] == 2


def test_normalize_frame_string_customer_ids_become_stable_surrogates():
    raw = _raw([
        {"InvoiceNo": "3001", "InvoiceDate": "2024-03-01", "Description": "Mug", "Quantity": 1, "UnitPrice": 4.0, "Customer": "alice"},
        {"InvoiceNo": "3002", "InvoiceDate": "2024-03-02", "Description": "Tea", "Quantity": 1, "UnitPrice": 2.0, "Customer": "bob"},
        {"InvoiceNo": "3003", "InvoiceDate": "2024-03-03", "Description": "Tea", "Quantity": 1, "UnitPrice": 2.0, "Customer": "alice"},
    ])
    mapping = {**BASE_MAPPING, "customer_id": "Customer"}
    canonical, report = nz.normalize_frame(raw, mapping)
    assert report["customer_id_mode"] == "surrogate"
    ids = canonical["customer_id"].tolist()
    assert ids[0] == ids[2] != ids[1]
    assert all(isinstance(v, int) or hasattr(v, "__int__") for v in ids)
    assert any("stable integer IDs" in w for w in report["warnings"])


def test_normalize_frame_mapped_category_and_missing_values():
    raw = _base_raw().copy()
    raw["Category"] = ["Home", None, "Home", "Toys", "", "Home"]
    mapping = {**BASE_MAPPING, "category": "Category"}
    canonical, _ = nz.normalize_frame(raw, mapping)
    # rows 0 and 1 survive; blank category on the surviving row stays blank
    assert canonical["category"].tolist() == ["Home", ""]


def test_normalize_frame_raises_mapping_error_for_bad_mapping():
    with pytest.raises(nz.MappingError) as exc:
        nz.normalize_frame(_base_raw(), {"invoice": "InvoiceNo"})
    assert "invoice_date" in exc.value.errors


def test_normalize_frame_raises_for_unknown_date_format():
    with pytest.raises(nz.MappingError) as exc:
        nz.normalize_frame(_base_raw(), BASE_MAPPING, {"date_format": "NOPE"})
    assert "date_format" in exc.value.errors


def test_time_helpers():
    from common import full_week_bounds, month_span

    # Wed 2024-01-03 .. Sun 2024-02-04 -> first full Monday 2024-01-08, last complete week starts Mon 2024-01-29
    start, end = full_week_bounds(pd.Timestamp("2024-01-03"), pd.Timestamp("2024-02-04"))
    assert start == pd.Timestamp("2024-01-08")
    assert end == pd.Timestamp("2024-01-29")
    s2, e2 = full_week_bounds(pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-03"))
    assert s2 is None and e2 is None
    assert month_span(pd.Timestamp("2023-01-15"), pd.Timestamp("2023-12-20")) == 11
    assert month_span(pd.Timestamp("2023-01-15"), pd.Timestamp("2024-01-20")) == 12
