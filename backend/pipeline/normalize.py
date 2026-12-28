"""RetailPulse Phase 1 - upload introspection, column mapping and normalization.

This module turns an arbitrary order export (CSV / XLSX / XLS) into the canonical
order-line table the analytics pipeline expects.  It deliberately contains no
FastAPI code so both the API layer and the tests can call it directly.

Canonical columns produced by :func:`normalize_frame`::

    invoice, stock_code, description, quantity, invoice_date, price,
    customer_id, country, category, is_return

Unmapped source columns are never retained.  Returns/cancellation rows, duplicates
and non-positive lines are handled later by ``01_prepare_data.py`` so their counts
stay in one place.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Limits and accepted options
# ---------------------------------------------------------------------------
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_ROWS = 2_000_000
MAX_COLUMNS = 80
ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls"}
STAGING_TTL_HOURS = 24

CANONICAL_FIELDS: list[dict[str, Any]] = [
    {"key": "invoice", "label": "Order / invoice ID", "required": True, "type": "string",
     "hint": "Order reference. Leading zeros are preserved."},
    {"key": "invoice_date", "label": "Order date", "required": True, "type": "date",
     "hint": "When the order was placed."},
    {"key": "description", "label": "Product name / description", "required": True, "type": "string",
     "hint": "What was sold."},
    {"key": "quantity", "label": "Quantity", "required": True, "type": "number",
     "hint": "Units per line. Negative values are treated as returns."},
    {"key": "price", "label": "Unit price", "required": False, "type": "number",
     "hint": "Price per unit in your currency."},
    {"key": "revenue", "label": "Line revenue (if no unit price)", "required": False, "type": "number",
     "hint": "Order-line total. Used to derive unit price when a unit price column is missing."},
    {"key": "stock_code", "label": "Product / SKU code", "required": False, "type": "string",
     "hint": "Optional. Derived from the description when missing."},
    {"key": "category", "label": "Category", "required": False, "type": "string",
     "hint": "Optional. Top 10 categories are kept; the rest become 'Other'."},
    {"key": "customer_id", "label": "Customer ID", "required": False, "type": "string",
     "hint": "Needed for segments, churn/CLV and targeting. Never map names, emails or addresses."},
    {"key": "country", "label": "Country", "required": False, "type": "string",
     "hint": "Optional. Blank becomes 'Unknown'."},
    {"key": "is_return", "label": "Return / cancellation flag", "required": False, "type": "boolean",
     "hint": "Optional. Negative quantities are always treated as returns."},
]
CANONICAL_KEYS: list[str] = [f["key"] for f in CANONICAL_FIELDS]
FIELD_LABELS: dict[str, str] = {f["key"]: f["label"] for f in CANONICAL_FIELDS}
REQUIRED_FIELDS = ["invoice", "invoice_date", "description", "quantity"]

DATE_FORMATS: dict[str, str | None] = {
    "auto": None,
    "YMD": "%Y-%m-%d",
    "DMY": "%d/%m/%Y",
    "MDY": "%m/%d/%Y",
    "DMY_DASH": "%d-%m-%Y",
    "MDY_DASH": "%m-%d-%Y",
    "YMD_SLASH": "%Y/%m/%d",
    "DMY_DOT": "%d.%m.%Y",
    "YMD_HMS": "%Y-%m-%d %H:%M:%S",
    "DMY_HMS": "%d/%m/%Y %H:%M:%S",
    "MDY_HMS": "%m/%d/%Y %H:%M:%S",
}

CURRENCIES: dict[str, dict[str, str]] = {
    "GBP": {"symbol": "£", "name": "British Pound"},
    "USD": {"symbol": "$", "name": "US Dollar"},
    "EUR": {"symbol": "€", "name": "Euro"},
    "AUD": {"symbol": "A$", "name": "Australian Dollar"},
    "CAD": {"symbol": "C$", "name": "Canadian Dollar"},
    "INR": {"symbol": "₹", "name": "Indian Rupee"},
    "SGD": {"symbol": "S$", "name": "Singapore Dollar"},
    "AED": {"symbol": "د.إ", "name": "UAE Dirham"},
    "ZAR": {"symbol": "R", "name": "South African Rand"},
    "JPY": {"symbol": "¥", "name": "Japanese Yen"},
    "CHF": {"symbol": "CHF ", "name": "Swiss Franc"},
    "SEK": {"symbol": "kr ", "name": "Swedish Krona"},
    "NZD": {"symbol": "NZ$", "name": "New Zealand Dollar"},
    "BRL": {"symbol": "R$", "name": "Brazilian Real"},
    "MXN": {"symbol": "MX$", "name": "Mexican Peso"},
    "PLN": {"symbol": "zł ", "name": "Polish Zloty"},
    "DKK": {"symbol": "kr ", "name": "Danish Krone"},
    "NOK": {"symbol": "kr ", "name": "Norwegian Krone"},
}


class MappingError(Exception):
    """Field-level mapping/parsing validation error (HTTP 400)."""

    def __init__(self, message: str, errors: dict[str, str] | None = None):
        super().__init__(message)
        self.message = message
        self.errors: dict[str, str] = errors or {}


class UploadFormatError(Exception):
    """A file-level problem with an upload (bad format / limits)."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Header synonyms for auto-suggestion
# ---------------------------------------------------------------------------
SYNONYMS: dict[str, list[str]] = {
    "invoice": [
        "invoice", "invoice_no", "invoice_number", "invoiceno", "invoice_id", "invoiceid",
        "order_id", "orderid", "order_no", "orderno", "order_number", "ordernumber", "order",
        "order_ref", "bill_no", "bill_number", "receipt_no", "receipt_number", "transaction_id",
        "transaction_no", "txn_id", "sales_order", "doc_no", "document_no", "sales_invoice",
        "inv_no", "invno", "order_line_ref", "reference", "ref_no",
    ],
    "invoice_date": [
        "invoice_date", "invoicedate", "invoice_dt", "order_date", "orderdate", "date",
        "purchase_date", "sale_date", "sales_date", "transaction_date", "trans_date",
        "created_at", "order_ts", "order_datetime", "billed_date", "shipping_date", "date_of_sale",
    ],
    "description": [
        "description", "product", "product_name", "productname", "product_description",
        "item", "item_name", "item_description", "item_desc", "title", "name", "details",
        "product_title", "line_item", "lineitem",
    ],
    "quantity": [
        "quantity", "qty", "units", "unit_qty", "qty_sold", "quantity_sold", "quantity_ordered",
        "items", "count", "n_units", "sold_qty", "order_qty", "line_quantity", "pcs",
    ],
    "price": [
        "price", "unit_price", "unitprice", "price_per_unit", "sale_price", "selling_price",
        "retail_price", "item_price", "unit_rate", "rate", "price_each", "each_price",
    ],
    "revenue": [
        "revenue", "line_revenue", "total", "total_price", "total_amount", "amount",
        "line_total", "sales", "sales_amount", "net_sales", "gross_sales", "line_amount",
        "order_value", "spend", "turnover", "total_sales", "total_sales_value", "extended_price",
        "item_total", "line_value", "gross_amount",
    ],
    "stock_code": [
        "stock_code", "stockcode", "sku", "sku_code", "product_id", "productid", "product_code",
        "item_code", "item_id", "article_no", "article", "article_number", "code", "item_number",
    ],
    "category": [
        "category", "category_name", "department", "product_category", "product_group",
        "group", "collection", "family", "type", "class", "segment_name", "department_name",
    ],
    "customer_id": [
        "customer_id", "customerid", "customer", "cust_id", "customer_number", "customer_no",
        "cust_no", "customer_code", "client_id", "clientid", "user_id", "userid", "account_id",
        "buyer_id", "member_id", "customer_ref", "client_no",
    ],
    "country": [
        "country", "country_name", "countryname", "ship_country", "billing_country", "nation",
        "market", "destination_country", "customer_country",
    ],
    "is_return": [
        "is_return", "isreturn", "return", "returned", "is_returned", "is_cancelled",
        "is_canceled", "cancelled", "canceled", "cancellation", "is_refund", "refund",
        "refunded", "return_flag", "returned_flag", "credit_note",
    ],
}

_TYPE_HINT: dict[str, set[str]] = {
    "invoice_date": {"date"},
    "quantity": {"number"},
    "price": {"number"},
    "revenue": {"number"},
    "is_return": {"boolean", "number"},
    "description": {"string"},
    "category": {"string"},
    "country": {"string"},
    "stock_code": {"string", "number"},
    "customer_id": {"string", "number"},
    "invoice": {"string", "number"},
}

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_CURRENCY_RE = re.compile(r"[£$€¥₹₩₽₺₪₫฿₴₦₱]")


def _norm_header(name: Any) -> str:
    s = str(name).strip().lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def _compact(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


# ---------------------------------------------------------------------------
# Type inference helpers
# ---------------------------------------------------------------------------
def _looks_like_number(v: str) -> bool:
    s = v.strip()
    if not s:
        return False
    s = re.sub(r"[£$€¥₹₩₽₺₪₫฿₴₦₱\s]", "", s)
    raw = s
    if s.startswith("(") and s.endswith(")"):
        s = s[1:-1]
    s = s.lstrip("+-")
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", s):
        return True
    if re.fullmatch(r"\d+(\.\d+)?", s.replace(",", ".")) and ("," not in s or s.count(",") == 1):
        return True
    if raw == "":
        return False
    return False


def _looks_like_date(v: str) -> bool:
    s = v.strip()
    if not s:
        return False
    if re.match(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2})?)?$", s):
        return True
    if re.match(r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}([ T]\d{1,2}:\d{2}(:\d{2})?)?$", s):
        return True
    if re.match(r"^\d{1,2}[\s-][A-Za-z]{3,9}[\s,-]+\d{2,4}$", s):
        return True
    if re.match(r"^[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{2,4}$", s):
        return True
    return False


_TRUE_STRINGS = {
    "true", "t", "yes", "y", "1", "1.0", "return", "returned", "cancelled", "canceled",
    "refund", "refunded", "is_return", "x",
}


def _looks_like_bool(v: str) -> bool:
    return v.strip().lower() in (_TRUE_STRINGS | {"false", "f", "no", "n", "0", "0.0", "none", "sale", "completed"})


def infer_column_type(series: pd.Series) -> str:
    s = series.dropna()
    if s.empty:
        return "empty"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "date"
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_numeric_dtype(series):
        return "number"
    txt = s.astype(str).str.strip()
    txt = txt[txt != ""].head(300)
    if txt.empty:
        return "empty"
    n = len(txt)
    if sum(_looks_like_number(v) for v in txt) / n >= 0.9:
        return "number"
    if sum(_looks_like_date(v) for v in txt) / n >= 0.9:
        return "date"
    if sum(_looks_like_bool(v) for v in txt) / n >= 0.9:
        return "boolean"
    return "string"


# ---------------------------------------------------------------------------
# Mapping suggestion + validation
# ---------------------------------------------------------------------------
def suggest_mapping(columns: list[str], types: dict[str, str] | None = None) -> dict[str, str | None]:
    """Suggest one source column per canonical field using header synonyms + types."""
    types = types or {}
    col_norm = {c: _norm_header(c) for c in columns}
    col_compact = {c: _compact(c) for c in columns}
    scored: list[tuple[float, str, str]] = []
    for field, syns in SYNONYMS.items():
        syn_norm = [_norm_header(s) for s in syns]
        syn_compact = {_compact(s) for s in syns}
        syn_tokens = [(set(s.split()), s) for s in syn_norm]
        for col in columns:
            cn, cc = col_norm[col], col_compact[col]
            tokens = set(cn.split())
            score = 0.0
            if cn in syn_norm or cc in syn_compact:
                score = 100.0
            else:
                best_tok = 0.0
                for stok, _ in syn_tokens:
                    if not stok:
                        continue
                    if stok <= tokens:
                        best_tok = max(best_tok, 80.0 if len(stok) > 1 else 65.0)
                    elif len(stok) == 1 and len(cn) >= 3:
                        tok = next(iter(stok))
                        if len(tok) >= 3 and (tok in tokens or (len(tok) >= 4 and tok in cn)):
                            best_tok = max(best_tok, 45.0)
                score = best_tok
            if score <= 0:
                continue
            ctype = types.get(col)
            if ctype:
                if ctype in _TYPE_HINT.get(field, set()):
                    score += 8.0
                elif ctype != "empty" and ctype not in _TYPE_HINT.get(field, set()):
                    score -= 12.0
            scored.append((score, field, col))

    scored.sort(key=lambda t: (-t[0], t[1], t[2]))
    assigned: dict[str, str | None] = {f: None for f in CANONICAL_KEYS}
    used_cols: set[str] = set()
    for score, field, col in scored:
        if score < 55.0:
            break
        if assigned[field] is not None or col in used_cols:
            continue
        assigned[field] = col
        used_cols.add(col)

    # If only revenue-like columns were mapped to price/revenue, prefer revenue for
    # "total/amount" columns: handled by synonyms; nothing else to do here.
    return assigned


def validate_mapping(mapping: Any, columns: list[str]) -> tuple[dict[str, str | None], dict[str, str], list[str]]:
    """Return (cleaned_mapping, errors, warnings). errors is keyed by canonical field or option."""
    errors: dict[str, str] = {}
    warnings: list[str] = []
    if not isinstance(mapping, dict):
        return {f: None for f in CANONICAL_KEYS}, {"mapping": "Mapping must be an object of canonical field → source column."}, []
    unknown = [k for k in mapping if k not in CANONICAL_KEYS]
    if unknown:
        errors["mapping"] = f"Unknown mapping target(s): {', '.join(sorted(unknown))}."
    col_set = set(columns)
    cleaned: dict[str, str | None] = {}
    for f in CANONICAL_KEYS:
        v = mapping.get(f)
        if v is None:
            cleaned[f] = None
            continue
        v = str(v).strip()
        if v == "":
            cleaned[f] = None
            continue
        if v not in col_set:
            errors[f] = f"Column '{v}' is not in the uploaded file."
            cleaned[f] = None
            continue
        cleaned[f] = v

    for f in REQUIRED_FIELDS:
        if not cleaned.get(f) and f not in errors:
            errors[f] = f"{FIELD_LABELS[f]} is required — choose the column that contains it."

    if not cleaned.get("price") and not cleaned.get("revenue") and "price" not in errors and "revenue" not in errors:
        msg = "Map either a unit price or a line revenue column (unit price is preferred)."
        errors["price"] = msg
        errors["revenue"] = msg

    # Duplicate source columns.
    seen: dict[str, list[str]] = {}
    for f, col in cleaned.items():
        if col:
            seen.setdefault(col, []).append(f)
    for col, fields in seen.items():
        if len(fields) > 1:
            names = ", ".join(FIELD_LABELS[f] for f in fields)
            for f in fields:
                errors[f] = f"Column '{col}' is mapped more than once ({names}). Each column can feed only one field."

    if cleaned.get("price") and cleaned.get("revenue"):
        warnings.append("Both unit price and line revenue are mapped — unit price will be used.")
    return cleaned, errors, warnings


# ---------------------------------------------------------------------------
# Value parsing
# ---------------------------------------------------------------------------
def _stringify_id(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.astype("string").fillna("").str.strip()
    if pd.api.types.is_numeric_dtype(series):
        def fmt(v: Any) -> str:
            if pd.isna(v):
                return ""
            try:
                f = float(v)
                if f.is_integer() and abs(f) < 1e16:
                    return str(int(f))
                return ("%f" % f).rstrip("0").rstrip(".")
            except (TypeError, ValueError):
                return str(v)
        return series.map(fmt).astype("string").str.strip()
    s = series.astype("string").fillna("").str.strip()
    return s.str.replace(r"^'", "", regex=True)


def parse_number(series: pd.Series) -> pd.Series:
    """Parse numeric strings (currency symbols, thousands separators, (negatives))."""
    if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
        out = pd.to_numeric(series, errors="coerce").astype("float64")
    else:
        s = series.astype("string").str.strip()
        s = s.mask(s == "", pd.NA)
        paren = s.str.match(r"^\(.*\)$", na=False).fillna(False)
        s = s.str.replace(r"^\((.*)\)$", r"\1", regex=True)
        s = s.str.replace(_CURRENCY_RE, "", regex=True)
        s = s.str.replace(r"\u00a0", "", regex=False)
        thousands = s.str.match(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$", na=False).fillna(False)
        s = s.mask(thousands, s.str.replace(",", "", regex=False))
        comma_dec = s.str.match(r"^[+-]?\d+,\d+$", na=False).fillna(False)
        s = s.mask(comma_dec, s.str.replace(",", ".", regex=False))
        s = s.str.replace(WS_ANY_RE, "", regex=True)
        s = s.str.replace(r"[^0-9eE+\-.]", "", regex=True)
        out = pd.to_numeric(s, errors="coerce").astype("float64")
        out = out.mask(paren, -out)
    return out.replace([np.inf, -np.inf], np.nan)


WS_ANY_RE = re.compile(r"\s+")
_YMD_LIKE = re.compile(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}")
_NUM_LIKE = re.compile(r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}")


def parse_dates(series: pd.Series, date_format: str = "auto") -> tuple[pd.Series, str]:
    """Parse an order-date column.

    Returns ``(parsed, format_used)``.  In ``auto`` mode, mixed day-first and
    month-first numeric dates (e.g. 01/02/2024 with no value proving the order) raise
    :class:`MappingError` instead of silently guessing.
    """
    if date_format not in DATE_FORMATS:
        raise MappingError("Choose a valid date format.", {"date_format": f"Unknown date format '{date_format}'."})
    if pd.api.types.is_datetime64_any_dtype(series):
        return pd.to_datetime(series, errors="coerce"), "excel_datetime"

    fmt = DATE_FORMATS[date_format]
    s = series.astype("string").str.strip()
    s = s.mask(s == "", pd.NA)

    if fmt is not None:
        out = pd.to_datetime(s, format=fmt, errors="coerce")
        return out, date_format

    # ---- auto mode ---------------------------------------------------------
    missing = s.isna()
    ymd_mask = (s.str.match(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", na=False) | missing).fillna(True)
    num_mask = (s.str.match(r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}", na=False) & ~missing).fillna(False)
    other_mask = (~ymd_mask & ~num_mask).fillna(False)

    parsed_ymd = pd.to_datetime(s.where(ymd_mask & ~missing), format="mixed", errors="coerce")
    parsed_other = pd.to_datetime(s.where(other_mask), format="mixed", errors="coerce")

    parsed_num = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    used = "auto_iso"
    if num_mask.any():
        first = pd.to_numeric(s.str.extract(r"^(\d{1,2})[-/.]", expand=False), errors="coerce")
        second = pd.to_numeric(s.str.extract(r"^\d{1,2}[-/.](\d{1,2})[-/.]", expand=False), errors="coerce")
        first_num = first.where(num_mask)
        second_num = second.where(num_mask)
        has_dmy = bool((first_num > 12).any())
        has_mdy = bool((second_num > 12).any())
        if has_dmy and has_mdy:
            raise MappingError(
                "The date column mixes day-first and month-first values.",
                {"invoice_date": "Date column mixes day-first and month-first dates. Choose a single date format in the mapping step."},
            )
        if not has_dmy and not has_mdy:
            sample = s.where(num_mask).dropna().head(3).tolist()
            raise MappingError(
                "The date column is ambiguous.",
                {"invoice_date": (
                    "Dates like " + ", ".join(f"'{v}'" for v in sample) +
                    " could be day-first or month-first. Choose a date format in the mapping step."
                )},
            )
        parsed_num = pd.to_datetime(s.where(num_mask), format="mixed", dayfirst=has_dmy, errors="coerce")
        used = "auto_dmy" if has_dmy else "auto_mdy"

    out = parsed_ymd
    if num_mask.any():
        out = out.where(~num_mask, parsed_num)
    if other_mask.any():
        out = out.where(~other_mask, parsed_other)
    out = pd.to_datetime(out, errors="coerce")
    return out, used


def parse_bool(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False).astype(bool)
    if pd.api.types.is_numeric_dtype(series):
        return series.fillna(0).astype("float64").ne(0)
    s = series.astype("string").fillna("").str.strip().str.lower()
    return s.isin(_TRUE_STRINGS).astype(bool)


def _clean_description(series: pd.Series) -> pd.Series:
    s = series.astype("string").fillna("")
    s = s.str.replace(_TAG_RE, "", regex=True)
    s = s.str.replace(_WS_RE, " ", regex=True).str.strip()
    return s.astype(object).where(s != "", "")


def _customer_ids(series: pd.Series) -> tuple[pd.Series, str]:
    txt = _stringify_id(series)
    txt = txt.mask(txt == "", pd.NA)
    if txt.dropna().empty:
        return pd.Series(pd.NA, index=series.index, dtype="Int64"), "none"
    num = pd.to_numeric(txt, errors="coerce")
    nonnull = txt.notna()
    if bool(num[nonnull].notna().all()) and bool((num[nonnull] == np.floor(num[nonnull])).all()):
        ids = num.round().astype("Int64")
        return ids, "numeric"
    uniq = sorted(txt.dropna().unique().tolist())
    mapping = {v: 100001 + i for i, v in enumerate(uniq)}
    ids = txt.map(mapping).astype("Int64")
    return ids, "surrogate"


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------
def normalize_frame(
    df_raw: pd.DataFrame,
    mapping: dict[str, Any],
    options: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Validate ``mapping`` and convert ``df_raw`` into the canonical order-line table.

    Raises :class:`MappingError` for mapping/date-format problems.  Row-level problems
    (unparseable date, non-numeric quantity/price, empty invoice) are counted in the
    returned report and excluded from the canonical table.
    """
    options = dict(options or {})
    columns = [str(c) for c in df_raw.columns]
    cleaned, errors, warnings = validate_mapping(mapping, columns)
    date_format = str(options.get("date_format") or "auto")
    if date_format not in DATE_FORMATS:
        errors["date_format"] = f"Unknown date format '{date_format}'."
    if errors:
        first = next(iter(errors.values()))
        raise MappingError(first, errors)

    df = df_raw.reset_index(drop=True)
    n_raw = int(len(df))
    row_numbers = pd.Series(np.arange(n_raw) + 2, index=df.index)  # header is row 1

    def col(field: str) -> pd.Series:
        src = cleaned.get(field)
        if not src:
            return pd.Series([pd.NA] * n_raw, index=df.index, dtype="object")
        return df[src]

    invoice_s = _stringify_id(col("invoice"))
    empty_invoice = invoice_s == ""

    parsed_date, date_used = parse_dates(col("invoice_date"), date_format)
    invalid_date = parsed_date.isna()

    qty = parse_number(col("quantity"))
    invalid_qty = qty.isna()

    price_src = cleaned.get("price")
    revenue_src = cleaned.get("revenue")
    if price_src:
        price = parse_number(col("price"))
        invalid_price = price.isna()
        price_source = "unit_price"
    else:
        revenue = parse_number(col("revenue"))
        # price = revenue / quantity for non-zero quantity; zero quantity is left to cleaning.
        with np.errstate(divide="ignore", invalid="ignore"):
            price = revenue / qty.where(qty != 0)
        price = price.replace([np.inf, -np.inf], np.nan)
        invalid_price = revenue.isna() | (price.isna() & qty.notna() & (qty != 0))
        price_source = "derived_from_line_revenue"
    price = price.where(np.isfinite(price))

    valid_mask = (~empty_invoice) & (~invalid_date) & (~invalid_qty) & (~invalid_price)

    def examples(mask: pd.Series) -> list[int]:
        return [int(x) for x in row_numbers[mask].head(5).tolist()]

    bad_examples: dict[str, list[int]] = {}
    for name, mask in (
        ("invoice", empty_invoice), ("invoice_date", invalid_date),
        ("quantity", invalid_qty), ("price", invalid_price),
    ):
        if bool(mask.any()):
            bad_examples[name] = examples(mask)

    cust_ids, customer_mode = _customer_ids(col("customer_id")) if cleaned.get("customer_id") else (
        pd.Series(pd.NA, index=df.index, dtype="Int64"), "none"
    )

    if cleaned.get("description"):
        desc = _clean_description(col("description"))
    else:
        desc = pd.Series([""] * n_raw, index=df.index, dtype="object")

    if cleaned.get("stock_code"):
        stock = _stringify_id(col("stock_code"))
    else:
        stock = pd.Series([""] * n_raw, index=df.index, dtype="object")

    if cleaned.get("category"):
        cat = col("category").astype("string").fillna("").str.strip()
        cat = cat.astype(object).where(cat != "", "")
    else:
        cat = pd.Series([""] * n_raw, index=df.index, dtype="object")

    if cleaned.get("country"):
        country = col("country").astype("string").fillna("").str.strip()
        country = country.astype(object).where(country != "", "")
    else:
        country = pd.Series([""] * n_raw, index=df.index, dtype="object")

    is_return = parse_bool(col("is_return")) if cleaned.get("is_return") else pd.Series(False, index=df.index, dtype=bool)

    canonical = pd.DataFrame({
        "invoice": invoice_s.astype(object),
        "stock_code": stock.astype(object),
        "description": desc.astype(object),
        "quantity": qty.astype("float64"),
        "invoice_date": parsed_date,
        "price": price.astype("float64"),
        "customer_id": cust_ids.astype("Int64"),
        "country": country.astype(object),
        "category": cat.astype(object),
        "is_return": is_return.astype(bool),
    })
    canonical = canonical.loc[valid_mask.to_numpy()].reset_index(drop=True)

    report: dict[str, Any] = {
        "rows_raw": n_raw,
        "rows_valid": int(len(canonical)),
        "empty_invoice_rows": int(empty_invoice.sum()),
        "invalid_date_rows": int(invalid_date.sum()),
        "invalid_quantity_rows": int(invalid_qty.sum()),
        "invalid_price_rows": int(invalid_price.sum()),
        "date_format_requested": date_format,
        "date_format_used": date_used,
        "price_source": price_source,
        "customer_id_mode": customer_mode,
        "bad_row_examples": bad_examples,
        "warnings": list(warnings),
        "mapped_fields": {k: v for k, v in cleaned.items() if v},
    }
    if customer_mode == "surrogate":
        report["warnings"].append(
            "Non-numeric customer IDs were mapped to stable integer IDs in sorted order for modelling."
        )
    if not price_src and revenue_src:
        report["warnings"].append("Unit price was derived as line revenue ÷ quantity.")
    return canonical, report


# ---------------------------------------------------------------------------
# File intake: CSV / XLSX / XLS
# ---------------------------------------------------------------------------
def _json_safe(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (pd.Timestamp,)):
        return v.isoformat(sep=" ") if not pd.isna(v) else None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        f = float(v)
        return None if not np.isfinite(f) else (int(f) if f.is_integer() else round(f, 6))
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (int, float, str)):
        return v
    return str(v)


def sample_rows_json(df: pd.DataFrame, n: int = 8) -> list[dict[str, Any]]:
    head = df.head(n)
    rows: list[dict[str, Any]] = []
    for _, row in head.iterrows():
        rows.append({str(c): _json_safe(row[c]) for c in df.columns})
    return rows


def sniff_csv_dialect(path: Path) -> tuple[str, str]:
    """Return (encoding, delimiter) for an uploaded CSV."""
    with open(path, "rb") as f:
        raw = f.read(65536)
    if not raw.strip():
        raise UploadFormatError("The CSV file is empty.")
    encoding = "utf-8-sig"
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            encoding = "cp1252"
            text = raw.decode("cp1252")
        except UnicodeDecodeError:
            encoding = "latin-1"
            text = raw.decode("latin-1", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip()][:30]
    if not lines:
        raise UploadFormatError("The CSV file is empty.")
    delim = ","
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines), delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        counts = {d: sum(ln.count(d) for ln in lines[:10]) for d in (",", ";", "\t", "|")}
        best = max(counts, key=lambda k: counts[k])
        if counts[best] > 0:
            delim = best
    return encoding, delim


def _validate_header(header: list[str]) -> list[str]:
    names = [str(h).strip() for h in header]
    if not names or all(n == "" for n in names):
        raise UploadFormatError("The file has no header row. Add a header row with one column name per field.")
    cleaned: list[str] = []
    for i, n in enumerate(names):
        if n == "" or n.lower().startswith("unnamed:"):
            raise UploadFormatError(f"Column {i + 1} has no header name. Give every column a header and re-upload.")
        cleaned.append(n)
    dupes = sorted({n for n in cleaned if cleaned.count(n) > 1})
    if dupes:
        raise UploadFormatError(f"Duplicate column name(s): {', '.join(dupes)}. Rename them so every column is unique.")
    if len(cleaned) > MAX_COLUMNS:
        raise UploadFormatError(
            f"The file has {len(cleaned)} columns; the limit is {MAX_COLUMNS}. Remove unused columns (especially personal data) and re-upload."
        )
    return cleaned


def read_table(path: Path, ext: str, sheet_name: str | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Read an uploaded CSV/XLSX/XLS into a raw DataFrame plus file metadata."""
    path = Path(path)
    ext = ext.lower()
    meta: dict[str, Any] = {"sheet_names": None, "selected_sheet": None, "encoding": None, "delimiter": None}
    if ext == ".csv":
        encoding, delim = sniff_csv_dialect(path)
        meta.update({"encoding": encoding, "delimiter": delim})
        with open(path, "r", encoding=encoding, newline="") as f:
            try:
                header = next(csv.reader(f, delimiter=delim))
            except StopIteration:
                raise UploadFormatError("The CSV file is empty.") from None
        seen: set[str] = set()
        for name in [str(h).strip() for h in header if str(h).strip() != ""]:
            if name in seen:
                raise UploadFormatError(f"Duplicate column name '{name}'. Rename the duplicate column so every column is unique.")
            seen.add(name)
        try:
            df = pd.read_csv(
                path, sep=delim, encoding=encoding, dtype=str, keep_default_na=True,
                na_values=["", "NA", "N/A", "null", "NULL", "None", "nan"],
                skip_blank_lines=True, engine="c",
            )
        except pd.errors.EmptyDataError:
            raise UploadFormatError("The CSV file has no data rows.") from None
        except pd.errors.ParserError as exc:
            raise UploadFormatError(
                f"The CSV file is malformed (a row has the wrong number of fields or broken quoting): {str(exc)[:160]}"
            ) from None
        # A trailing delimiter adds an unnamed column that is empty everywhere; drop it.
        df = df.drop(columns=[c for c in df.columns if str(c).lower().startswith("unnamed:") and df[c].isna().all()], errors="ignore")
        df.columns = [str(c).strip() for c in df.columns]
        _validate_header(list(df.columns))
    elif ext in (".xlsx", ".xls"):
        try:
            xl = pd.ExcelFile(path, engine="calamine")
        except Exception as exc:  # noqa: BLE001
            raise UploadFormatError(f"The Excel file could not be opened: {type(exc).__name__}. Check that it is not corrupt or password-protected.") from None
        sheets = list(xl.sheet_names)
        if not sheets:
            raise UploadFormatError("The Excel file has no sheets.")
        chosen = sheet_name if sheet_name else None
        df = None
        if chosen is not None:
            if chosen not in sheets:
                raise UploadFormatError(f"Sheet '{chosen}' was not found. Available sheets: {', '.join(sheets)}.")
            try:
                df = pd.read_excel(xl, sheet_name=chosen)
            except Exception as exc:  # noqa: BLE001
                raise UploadFormatError(f"Sheet '{chosen}' could not be read: {type(exc).__name__}.") from None
            if df.empty:
                raise UploadFormatError(f"Sheet '{chosen}' is empty.")
        else:
            for sh in sheets:
                try:
                    cand = pd.read_excel(xl, sheet_name=sh)
                except Exception:  # noqa: BLE001
                    continue
                if not cand.empty:
                    df = cand
                    chosen = sh
                    break
            if df is None or df.empty:
                raise UploadFormatError("The Excel workbook has no data in any sheet.")
        df = df.dropna(how="all").reset_index(drop=True)
        df = df.drop(columns=[c for c in df.columns if str(c).lower().startswith("unnamed:") and df[c].isna().all()], errors="ignore")
        df.columns = _validate_header([str(c) for c in df.columns])
        meta.update({"sheet_names": sheets, "selected_sheet": chosen})
    else:
        raise UploadFormatError("Only .csv, .xlsx and .xls files are supported.", status_code=415)

    # Drop rows that are completely empty across every column (e.g. trailing Excel rows).
    if len(df):
        df = df.dropna(how="all").reset_index(drop=True)
    if len(df.columns) > MAX_COLUMNS:
        raise UploadFormatError(f"The file has {len(df.columns)} columns; the limit is {MAX_COLUMNS}.")
    if len(df) == 0:
        raise UploadFormatError("The file has a header but no data rows.")
    if len(df) > MAX_ROWS:
        raise UploadFormatError(
            f"The file has {len(df):,} rows; the limit is {MAX_ROWS:,}. Split or aggregate the export and try again.",
            status_code=413,
        )
    return df, meta


def introspect(df: pd.DataFrame, meta: dict[str, Any]) -> dict[str, Any]:
    """Build the upload introspection payload (columns, types, preview, suggested mapping)."""
    columns = [str(c) for c in df.columns]
    types = {c: infer_column_type(df[c]) for c in columns}
    suggested = suggest_mapping(columns, types)
    return {
        "columns": [{"name": c, "inferred_type": types[c]} for c in columns],
        "sample_rows": sample_rows_json(df, 8),
        "row_count": int(len(df)),
        "suggested_mapping": suggested,
        "sheet_names": meta.get("sheet_names"),
        "selected_sheet": meta.get("selected_sheet"),
        "canonical_fields": CANONICAL_FIELDS,
        "date_formats": list(DATE_FORMATS.keys()),
        "currencies": [{"code": k, "symbol": v["symbol"], "name": v["name"]} for k, v in CURRENCIES.items()],
    }
