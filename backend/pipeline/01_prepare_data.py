"""RetailPulse - Step 1: data preparation pipeline (demo + uploaded workspaces).

Inputs:
  * Demo: ``data/raw/online_retail_II.xlsx`` (UCI Online Retail II, two sheets)
  * Uploaded workspace: an already-mapped/normalized table stored by the workspace API

Outputs inside the configured processed directory:
  transactions.parquet, weekly_category.parquet, customer_features.parquet,
  customer_modeling.parquet, customer_refs.parquet (uploads only), eda_summary.json,
  prepare_meta.json (module availability + window metadata for step 2 / the API)

The built-in demo is kept behaviourally identical to v1 by passing ``is_demo=True``.
Run demo CLI: .venv\\Scripts\\python.exe backend\\pipeline\\01_prepare_data.py
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

_PIPELINE_DIR = Path(__file__).resolve().parent
if str(_PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(_PIPELINE_DIR))

from common import (  # noqa: E402
    DEMO_PROCESSED,
    DEMO_RAW,
    MIN_CHURN_CLASS_COUNT,
    MIN_CHURN_MODELING_CUSTOMERS,
    MIN_FORECAST_WEEKS,
    MIN_FORECAST_WEEKS_WITH_REVENUE,
    MIN_SEGMENT_CUSTOMERS,
    PipelineConfig,
    PipelineError,
    atomic_write_json,
    full_week_bounds,
    module_entry,
    month_span,
)

ROOT = Path(__file__).resolve().parents[2]
RAW = DEMO_RAW
OUT = DEMO_PROCESSED
CUTOFF = pd.Timestamp("2010-12-01")
OUTCOME_END = pd.Timestamp("2011-12-01")

# ---------------------------------------------------------------------------
# Category rules: derived from product description keywords (heuristic).
# The UCI dataset has no category column. First matching rule wins.
# ---------------------------------------------------------------------------
CATEGORY_RULES: list[tuple[str, list[str]]] = [
    ("Christmas", [
        "CHRISTMAS", "XMAS", "SANTA", "REINDEER", "SNOWMAN", "ADVENT", "NOEL",
        "MISTLETOE", "FATHER CHRISTMAS", "SNOWFLAKE", "ELVES", "ELF", "NATIVITY",
        "STOCKING", "WINTER WONDERLAND", "ANGEL", "ANGELS",
    ]),
    ("Lights & Candles", [
        "LIGHT", "LIGHTS", "T-LIGHT", "T-LIGHTS", "TEALIGHT", "TEALIGHTS",
        "LANTERN", "LANTERNS", "CANDLE", "CANDLES", "CANDLESTICK", "LAMP", "LAMPS",
        "NIGHT LIGHT", "GLOW", "CANDLE HOLDER", "FAIRY LIGHT", "TEA LIGHT",
    ]),
    ("Kitchen & Dining", [
        "MUG", "MUGS", "CUP", "CUPS", "TEA", "TEAPOT", "TEACUP", "COFFEE",
        "CAKE", "CAKESTAND", "CAKE STAND", "BOWL", "BOWLS", "PLATE", "PLATES",
        "JAR", "JARS", "JUG", "JUGS", "MILK", "SUGAR", "EGG", "EGGS", "COOK",
        "COOKING", "BAKING", "BAKE", "CUTLERY", "SPOON", "SPOONS", "FORK", "FORK",
        "KNIFE", "KNIVES", "TRAY", "TRAYS", "SAUCER", "SAUCERS", "APRON",
        "TEA TOWEL", "DISH", "DISHES", "SIEVE", "WHISK", "PAN", "PANS", "POT",
        "POTS", "SALT", "PEPPER", "OIL", "VINEGAR", "WINE", "GLASS", "BREAKFAST",
        "LUNCH", "KITCHEN", "NAPKIN", "NAPKINS", "PLACEMAT", "COASTER", "COASTERS",
        "CHOPSTICK", "CHOPSTICKS", "BOTTLE", "BOTTLES", "FLASK", "PICNIC",
        "BASKET", "BASKETS", "BREAD", "BISCUIT", "BISCUITS", "CHOCOLATE", "JAM",
        "HONEY", "SAUCE", "CASSEROLE", "DINNER", "RAMEKIN", "RAMEKINS",
        "STRAINER", "GRATER", "PESTLE", "MORTAR", "TABLE", "TABLECLOTH",
        "TABLE CLOTH", "PLATTER", "COLANDER", "TONGS", "LADLE", "SPATULA",
        "ROLLING PIN", "MIXING BOWL", "MEASURING", "CAFETIERE", "CREAM JUG",
        "CHOPPING", "CUTTING BOARD", "TEA BAG", "LUNCH BOX", "SANDWICH",
    ]),
    ("Bags & Luggage", [
        "BAG", "BAGS", "LUGGAGE", "SUITCASE", "TOTE", "PURSE", "WALLET",
        "HANDBAG", "SHOPPER", "RUCKSACK", "BACKPACK", "TRAVEL BAG", "WASHBAG",
        "TOILETRY BAG", "DOCUMENT BAG",
    ]),
    ("Stationery & Party", [
        "CARD", "CARDS", "PAPER", "NOTE", "NOTES", "NOTEBOOK", "PEN", "PENS",
        "PENCIL", "PENCILS", "STICKER", "STICKERS", "RIBBON", "RIBBONS", "WRAP",
        "WRAPPING", "GIFT", "GIFTS", "TAG", "TAGS", "ENVELOPE", "ENVELOPES",
        "PARTY", "BIRTHDAY", "BALLOON", "BALLOONS", "BUNTING", "CHALK", "BOARD",
        "BOARDS", "MAGNET", "MAGNETS", "CALENDAR", "DIARY", "BOOK", "BOOKS",
        "CRAFT", "CRAFTS", "DRAWING", "STAMP", "STATIONERY", "WRITING", "FOLDER",
        "ALBUM", "PHOTO", "POSTCARD", "GREETINGS", "GARLAND", "CONFETTI",
        "PINATA", "INVITATION", "PAINT", "COLOURING", "COLOURING BOOK", "SKETCH",
    ]),
    ("Jewellery & Accessories", [
        "NECKLACE", "NECKLACES", "BRACELET", "BRACELETS", "EARRING", "EARRINGS",
        "RING", "RINGS", "JEWEL", "JEWELS", "JEWELLERY", "JEWELRY", "BROOCH",
        "BROOCHES", "HAIR", "HAIRBAND", "SCARF", "SCARVES", "SUNGLASSES",
        "UMBRELLA", "UMBRELLAS", "WATCH", "WATCHES", "COMB", "BANGLE", "BANGLES",
        "PENDANT", "PENDANTS", "TIARA", "CUFFLINK", "CUFFLINKS", "FASCINATOR",
        "HAIR CLIP", "HAIR TIE", "WRISTBAND", "KEYRING", "KEYCHAIN", "PHONE",
        "MOBILE", "IPHONE", "PHONE CASE", "PHONE COVER",
    ]),
    ("Toys & Games", [
        "TOY", "TOYS", "GAME", "GAMES", "DOLL", "DOLLS", "TEDDY", "PUZZLE",
        "PUZZLES", "SKIPPING", "BALL", "BALLS", "KITE", "KITES", "CHESS",
        "DOMINO", "DOMINOES", "JIGSAW", "SOLDIER", "SOLDIERS", "PLAY",
        "PLAYHOUSE", "PLAYSET", "TRICYCLE", "ROCKING", "LUDO", "SNAKE", "SNAKES",
        "DRUM", "GUITAR", "PIANO", "XYLOPHONE", "BUBBLES", "SPACEBOY", "ROBOT",
        "MONSTER", "DINOSAUR", "FAIRY", "PIRATE", "MAGIC", "CHILDRENS",
    ]),
    ("Bath & Beauty", [
        "SOAP", "TOWEL", "TOWELS", "BATH", "SPONGE", "BRUSH", "BRUSHES", "CREAM",
        "PERFUME", "VANITY", "WASH", "LOOFAH", "SCENT", "COLOGNE", "SHOWER",
        "TOILETRY", "TOOTHBRUSH", "NAIL", "MANICURE", "PEDICURE", "BODY",
        "HAND CREAM", "BUBBLE BATH", "SALTS", "LOTION", "FOOT", "GROOMING",
        "SHAVE", "RAZOR",
    ]),
    ("Garden & Outdoor", [
        "GARDEN", "WATERING", "WATERING CAN", "FLOWER POT", "PLANT POT", "SEED",
        "SEEDS", "GREENHOUSE", "PARASOL", "WIND CHIME", "GNOME", "FENCE",
        "TRELLIS", "OUTDOOR", "HOSE", "LAWN", "PATIO", "BIRD HOUSE",
        "BIRD FEEDER", "FLOWER", "PLANT", "PLANTS", "BUTTERFLY", "BUG", "INSECT",
        "WINDMILL", "WELLINGTON", "WATER FEATURE",
    ]),
    ("Home Decor", [
        "FRAME", "FRAMES", "SIGN", "SIGNS", "CLOCK", "CLOCKS", "MIRROR",
        "MIRRORS", "VASE", "VASES", "CUSHION", "CUSHIONS", "COVER", "RUG", "RUGS",
        "MAT", "MATS", "HOOK", "HOOKS", "HANGER", "HANGERS", "DRAWER", "BOX",
        "BOXES", "STORAGE", "TIN", "TINS", "DOOR", "WALL", "ORNAMENT",
        "ORNAMENTS", "DECOR", "DECORATION", "DECORATIONS", "PICTURE", "PICTURES",
        "ART", "STATUE", "STATUES", "BIRD", "BIRDS", "HEART", "HEARTS", "WICKER",
        "WOOD", "WOODEN", "METAL", "CERAMIC", "SHELF", "SHELVES", "CABINET",
        "STOOL", "CHAIR", "BENCH", "LADDER", "COAT RACK", "DOORMAT", "DOOR MAT",
        "INCENSE", "HANGING", "MOBILE", "TAPESTRY", "THROW", "BLANKET",
        "BEDROOM", "BED", "PILLOW", "PILLOWCASE", "DUVET", "CURTAIN", "CLOTHES",
        "PEG", "PEGS", "IRONING", "LAUNDRY", "BASKET",
    ]),
]

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_COMPILED: list[tuple[str, re.Pattern[str]]] = []
for _cat, _kws in CATEGORY_RULES:
    _parts = ["(?<![A-Z0-9])" + re.escape(k) + "(?![A-Z0-9])" for k in _kws]
    _COMPILED.append((_cat, re.compile("|".join(_parts))))


def classify(desc_upper: str) -> str:
    for cat, pattern in _COMPILED:
        if pattern.search(desc_upper):
            return cat
    return "Other"


def pct(a: float, b: float) -> float:
    return round(float(a) / float(b) * 100.0, 2) if b else 0.0


FEATURE_COLS = [
    "customer_id", "country", "first_purchase", "last_purchase", "frequency", "monetary",
    "total_units", "n_products", "recency_days", "tenure_days", "avg_order_value",
    "avg_basket_units", "avg_days_between_orders", "active_months", "is_uk", "snapshot_date",
]
MODELING_COLS = [
    "customer_id", "country", "frequency", "monetary",
    "total_units", "n_products", "recency_days", "tenure_days", "avg_order_value",
    "avg_basket_units", "avg_days_between_orders", "orders_last_90d", "spend_last_90d",
    "active_months", "future_orders_12m", "future_spend_12m", "churn", "is_uk",
]


# ---------------------------------------------------------------------------
# Raw loading / cleaning
# ---------------------------------------------------------------------------
def load_demo_raw() -> pd.DataFrame:
    """Load the two UCI Online Retail II sheets into the original 8-column shape."""
    sheets = pd.read_excel(DEMO_RAW, sheet_name=None, engine="calamine")
    df = pd.concat(sheets.values(), ignore_index=True)
    df.columns = [
        "invoice", "stock_code", "description", "quantity",
        "invoice_date", "price", "customer_id", "country",
    ]
    df["invoice"] = df["invoice"].astype(str).str.strip()
    df["stock_code"] = df["stock_code"].astype(str).str.strip()
    df["description"] = (
        df["description"].fillna("").astype(str).str.replace(_TAG_RE, "", regex=True).str.strip()
    )
    df["country"] = df["country"].fillna("Unknown").astype(str).str.strip()
    df["customer_id"] = pd.to_numeric(df["customer_id"], errors="coerce").astype("Int64")
    return df


def _empty_quality() -> dict[str, int | float]:
    return {
        "rows_raw": 0,
        "invalid_invoice_removed": 0,
        "invalid_date_removed": 0,
        "invalid_quantity_removed": 0,
        "invalid_price_removed": 0,
        "duplicates_removed": 0,
        "cancelled_removed": 0,
        "non_product_removed": 0,
        "nonpositive_qty_removed": 0,
        "nonpositive_price_removed": 0,
        "rows_clean": 0,
        "missing_customer_rows_clean": 0,
        "missing_customer_revenue_share_pct": 0.0,
    }


def _clean_demo(raw: pd.DataFrame, cfg: PipelineConfig) -> tuple[pd.DataFrame, dict]:
    """Original v1 cleaning sequence, preserved so demo QA numbers do not move."""
    df = raw.copy()
    q = _empty_quality()
    q["rows_raw"] = int(len(df))

    before = len(df)
    df = df.loc[~df.duplicated()].copy()
    q["duplicates_removed"] = int(before - len(df))

    before = len(df)
    df["invoice_date"] = pd.to_datetime(df["invoice_date"], errors="coerce")
    df = df.loc[df["invoice_date"].notna()].copy()
    q["invalid_date_removed"] = int(before - len(df))

    before = len(df)
    cancelled = df["invoice"].str.upper().str.startswith("C")
    df = df.loc[~cancelled].copy()
    q["cancelled_removed"] = int(before - len(df))

    before = len(df)
    non_product = ~df["stock_code"].str[0].str.isdigit()
    df = df.loc[~non_product].copy()
    q["non_product_removed"] = int(before - len(df))

    before = len(df)
    df = df.loc[df["quantity"] > 0].copy()
    q["nonpositive_qty_removed"] = int(before - len(df))

    before = len(df)
    df = df.loc[df["price"] > 0].copy()
    q["nonpositive_price_removed"] = int(before - len(df))

    df["revenue"] = (df["quantity"].astype("float64") * df["price"].astype("float64")).round(4)
    df["date"] = df["invoice_date"].dt.normalize()
    q["rows_clean"] = int(len(df))
    q["missing_customer_rows_clean"] = int(df["customer_id"].isna().sum())
    q["missing_customer_revenue_share_pct"] = pct(
        df.loc[df["customer_id"].isna(), "revenue"].sum(), df["revenue"].sum()
    )

    desc_upper = df["description"].str.upper()
    uniq = pd.Series(desc_upper.unique())
    mapping = {d: classify(d) for d in uniq}
    df["category"] = desc_upper.map(mapping).fillna("Other")
    df["category_mode"] = "classifier_demo"
    return df, q


def _derive_stock_code(desc: str) -> str:
    digest = hashlib.sha1((desc or "").upper().encode("utf-8")).hexdigest()[:10].upper()
    return f"SKU-{digest}"


def _apply_top_categories(df: pd.DataFrame, max_named: int = 10) -> pd.DataFrame:
    """Normalize mapped categories and collapse everything outside the top named ones into Other."""
    cat = (
        df["category"]
        .fillna("")
        .astype(str)
        .str.replace(_TAG_RE, "", regex=True)
        .str.replace(_WS_RE, " ", regex=True)
        .str.strip()
    )
    # Title-case labels so "HOME DECOR" and "Home Decor" group together; keep ampersands.
    titled = cat.str.title()
    cat_upper_desc = df["description"].str.upper()
    uniq = pd.Series(cat_upper_desc.unique())
    fallback_map = {d: classify(d) for d in uniq}
    fallback = cat_upper_desc.map(fallback_map).fillna("Other")
    has_mapped = bool((titled != "").any())
    if has_mapped:
        cat = titled.where(titled != "", fallback)
        mode = "mapped"
        totals = df.assign(_cat=cat).groupby("_cat")["revenue"].sum().sort_values(ascending=False)
        keep = [c for c in totals.index if c != "Other"][:max_named]
        cat = cat.where(cat.isin(keep), "Other")
    else:
        cat = fallback
        mode = "classifier_fallback"
    out = df.copy()
    out["category"] = cat
    out["category_mode"] = mode
    return out


def _clean_generic(raw: pd.DataFrame, cfg: PipelineConfig, norm_report: dict) -> tuple[pd.DataFrame, dict]:
    """Clean an already-normalized upload. Every dropped row is counted."""
    q = _empty_quality()
    q["rows_raw"] = int(norm_report.get("rows_raw", len(raw)))
    # Rows dropped during mapping/normalization (bad invoice/date/quantity/price).
    q["invalid_invoice_removed"] = int(norm_report.get("empty_invoice_rows", 0))
    q["invalid_date_removed"] = int(norm_report.get("invalid_date_rows", 0))
    q["invalid_quantity_removed"] = int(norm_report.get("invalid_quantity_rows", 0))
    q["invalid_price_removed"] = int(norm_report.get("invalid_price_rows", 0))

    df = raw.copy()
    if df.empty:
        empty_cols = [
            "invoice", "stock_code", "description", "quantity", "invoice_date", "price",
            "customer_id", "customer_ref", "country", "revenue", "category", "date", "category_mode",
        ]
        for c in empty_cols:
            if c not in df.columns:
                df[c] = pd.Series(dtype="object")
        return df, q

    for col in ("invoice", "stock_code", "description", "country", "category", "customer_ref"):
        if col not in df.columns:
            df[col] = ""
        df[col] = df[col].fillna("").astype(str).str.strip()
    if "is_return" not in df.columns:
        df["is_return"] = False
    df["is_return"] = df["is_return"].fillna(False).astype(bool)
    df["invoice_date"] = pd.to_datetime(df["invoice_date"], errors="coerce")
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce")
    df["price"] = pd.to_numeric(df["price"], errors="coerce")

    # 1) exact duplicates on the canonical fields
    if cfg.remove_exact_duplicates:
        dup_cols = [
            c for c in (
                "invoice", "invoice_date", "description", "quantity", "price", "stock_code",
                "customer_id", "country", "category", "is_return",
            ) if c in df.columns
        ]
        before = len(df)
        df = df.loc[~df.duplicated(subset=dup_cols)].copy()
        q["duplicates_removed"] = int(before - len(df))

    # 2) returns / cancellations: explicit flag, negative quantity and/or configured prefix
    prefix = (cfg.return_prefix or "").strip().upper()
    ret_mask = df["is_return"].to_numpy(dtype=bool) | (df["quantity"] < 0).fillna(False).to_numpy()
    if prefix:
        ret_mask = ret_mask | df["invoice"].str.upper().str.startswith(prefix).to_numpy()
    before = len(df)
    df = df.loc[~pd.Series(ret_mask, index=df.index)].copy()
    q["cancelled_removed"] = int(before - len(df))

    # 3) non-positive quantity / price
    before = len(df)
    df = df.loc[df["quantity"] > 0].copy()
    q["nonpositive_qty_removed"] = int(before - len(df))
    before = len(df)
    df = df.loc[df["price"] > 0].copy()
    q["nonpositive_price_removed"] = int(before - len(df))

    df["description"] = df["description"].replace("", "(no description)")
    missing_sku = df["stock_code"] == ""
    if missing_sku.any():
        df.loc[missing_sku, "stock_code"] = df.loc[missing_sku, "description"].map(_derive_stock_code)
    df["country"] = df["country"].replace("", "Unknown")
    df["invoice_date"] = pd.to_datetime(df["invoice_date"])
    df["date"] = df["invoice_date"].dt.normalize()
    df["revenue"] = (df["quantity"].astype("float64") * df["price"].astype("float64")).round(4)
    if "customer_ref" not in df.columns:
        df["customer_ref"] = ""
    if "customer_id" in df.columns:
        df["customer_id"] = pd.to_numeric(df["customer_id"], errors="coerce").astype("Int64")

    df = _apply_top_categories(df)

    q["rows_clean"] = int(len(df))
    q["missing_customer_rows_clean"] = int(df["customer_id"].isna().sum()) if "customer_id" in df.columns else int(len(df))
    q["missing_customer_revenue_share_pct"] = pct(
        df.loc[df["customer_id"].isna(), "revenue"].sum() if "customer_id" in df.columns else df["revenue"].sum(),
        df["revenue"].sum(),
    )
    return df, q


# ---------------------------------------------------------------------------
# Feature tables, windows and EDA
# ---------------------------------------------------------------------------
def _build_customer_features(df: pd.DataFrame) -> pd.DataFrame:
    cust = df.dropna(subset=["customer_id"]).copy()
    if cust.empty:
        return pd.DataFrame(columns=FEATURE_COLS)
    cust["customer_id"] = cust["customer_id"].astype("int64")
    snapshot = df["date"].max() + pd.Timedelta(days=1)
    g = cust.groupby("customer_id")
    cf = g.agg(
        country=("country", lambda s: s.mode().iloc[0]),
        first_purchase=("date", "min"),
        last_purchase=("date", "max"),
        frequency=("invoice", "nunique"),
        monetary=("revenue", "sum"),
        total_units=("quantity", "sum"),
        n_products=("stock_code", "nunique"),
    )
    cf["recency_days"] = (snapshot - cf["last_purchase"]).dt.days
    cf["tenure_days"] = (snapshot - cf["first_purchase"]).dt.days
    cf["avg_order_value"] = (cf["monetary"] / cf["frequency"]).round(2)
    cf["avg_basket_units"] = (cf["total_units"] / cf["frequency"]).round(2)
    cf["avg_days_between_orders"] = (cf["tenure_days"] / cf["frequency"]).round(1)
    cust["ym"] = cust["date"].dt.to_period("M")
    cf["active_months"] = cust.groupby("customer_id")["ym"].nunique()
    cf = cf.reset_index()
    cf["is_uk"] = (cf["country"] == "United Kingdom").astype(int)
    cf["snapshot_date"] = snapshot.strftime("%Y-%m-%d")
    return cf[FEATURE_COLS]


def _build_modeling(df: pd.DataFrame, cust: pd.DataFrame, cfg: PipelineConfig) -> tuple[pd.DataFrame, dict]:
    """Build cutoff features + future outcome windows.

    Demo keeps the fixed v1 windows (Dec 2010 cutoff, 12-month outcome) exactly.
    Uploads derive the windows from the data: a 12-month outcome when the dataset
    spans >= 24 months, otherwise 6 months (or the explicitly requested value).
    """
    if cfg.is_demo:
        cutoff = CUTOFF
        outcome_end = OUTCOME_END
        eff_months = 12
        window_basis = "fixed_demo"
    else:
        requested = int(cfg.outcome_months) if cfg.outcome_months in (6, 12) else 12
        span_months = month_span(df["date"].min(), df["date"].max())
        if requested == 12 and span_months < 24:
            eff_months = 6
            window_basis = "auto_6m_short_history"
        else:
            eff_months = requested
            window_basis = "configured"
        outcome_end = df["date"].max().normalize() + pd.Timedelta(days=1)
        cutoff = outcome_end - pd.DateOffset(months=eff_months)

    hist = cust.loc[cust["date"] < cutoff]
    fut = cust.loc[(cust["date"] >= cutoff) & (cust["date"] < outcome_end)]
    feature_start = hist["date"].min() if len(hist) else None
    feature_end = hist["date"].max() if len(hist) else None
    windows = {
        "eff_outcome_months": int(eff_months),
        "cutoff_date": cutoff.strftime("%Y-%m-%d"),
        "outcome_end": outcome_end.strftime("%Y-%m-%d"),
        "feature_start": None if feature_start is None else feature_start.strftime("%Y-%m-%d"),
        "feature_end": None if feature_end is None else feature_end.strftime("%Y-%m-%d"),
        "feature_window": (
            f"{feature_start:%b %Y} - {feature_end:%b %Y}" if feature_start is not None else "none"
        ),
        "label_window": (
            f"{cutoff:%b %Y} - {(outcome_end - pd.Timedelta(days=1)):%b %Y} ({eff_months} months)"
        ),
        "window_basis": window_basis,
    }

    if hist.empty:
        return pd.DataFrame(columns=MODELING_COLS), windows

    hg = hist.groupby("customer_id")
    cm = hg.agg(
        country=("country", lambda s: s.mode().iloc[0]),
        first_purchase=("date", "min"),
        last_purchase=("date", "max"),
        frequency=("invoice", "nunique"),
        monetary=("revenue", "sum"),
        total_units=("quantity", "sum"),
        n_products=("stock_code", "nunique"),
    )
    cm["recency_days"] = (cutoff - cm["last_purchase"]).dt.days
    cm["tenure_days"] = (cutoff - cm["first_purchase"]).dt.days
    cm["avg_order_value"] = cm["monetary"] / cm["frequency"]
    cm["avg_basket_units"] = cm["total_units"] / cm["frequency"]
    cm["avg_days_between_orders"] = cm["tenure_days"] / cm["frequency"]

    win90 = hist.loc[hist["date"] >= cutoff - pd.Timedelta(days=90)].copy()
    win90["ym"] = win90["date"].dt.to_period("M")
    g90 = win90.groupby("customer_id")
    cm["orders_last_90d"] = g90["invoice"].nunique().reindex(cm.index).fillna(0)
    cm["spend_last_90d"] = g90["revenue"].sum().reindex(cm.index).fillna(0.0)
    hist = hist.copy()
    hist["ym"] = hist["date"].dt.to_period("M")
    cm["active_months"] = hist.groupby("customer_id")["ym"].nunique()

    if len(fut):
        fg = fut.groupby("customer_id")
        outcome = pd.DataFrame({
            "future_orders_12m": fg["invoice"].nunique(),
            "future_spend_12m": fg["revenue"].sum(),
        })
        cm = cm.join(outcome, how="left")
    else:
        cm["future_orders_12m"] = np.nan
        cm["future_spend_12m"] = np.nan
    cm["future_orders_12m"] = cm["future_orders_12m"].fillna(0).astype(int)
    cm["future_spend_12m"] = cm["future_spend_12m"].fillna(0.0).round(2)
    cm["churn"] = (cm["future_orders_12m"] == 0).astype(int)
    cm["is_uk"] = (cm["country"] == "United Kingdom").astype(int)
    cm = cm.reset_index()
    cm = cm.drop(columns=["first_purchase", "last_purchase"])
    return cm[MODELING_COLS], windows


def _generic_yoy(df: pd.DataFrame) -> tuple[float, str]:
    max_date = df["date"].max().normalize()
    period_end = max_date + pd.Timedelta(days=1)
    latest_start = period_end - pd.Timedelta(days=365)
    prev_start = period_end - pd.Timedelta(days=730)
    latest = float(df.loc[(df["date"] >= latest_start) & (df["date"] < period_end), "revenue"].sum())
    previous = float(df.loc[(df["date"] >= prev_start) & (df["date"] < latest_start), "revenue"].sum())
    has_prev = int((df["date"] < latest_start).sum()) > 0
    if not has_prev or previous <= 0:
        return 0.0, "Not enough history for year-over-year"
    return round((latest - previous) / previous * 100.0, 2), "Last 12 months vs prior 12 months"


def _eda_summary(df: pd.DataFrame, tx_week: pd.DataFrame, cf: pd.DataFrame, q: dict, cfg: PipelineConfig,
                 meta: dict) -> dict:
    total_rev = float(df["revenue"].sum())
    monthly = (
        df.assign(month=df["date"].dt.strftime("%Y-%m"))
        .groupby("month")
        .agg(revenue=("revenue", "sum"), orders=("invoice", "nunique"),
             customers=("customer_id", "nunique"), units=("quantity", "sum"))
        .reset_index()
    )

    country = (
        df.groupby("country")
        .agg(revenue=("revenue", "sum"), orders=("invoice", "nunique"),
             customers=("customer_id", "nunique"))
        .sort_values("revenue", ascending=False)
    )
    country_top = country.head(10).copy()
    country_rest = country.iloc[10:]
    if len(country_rest):
        country_top.loc["Other countries"] = [
            country_rest["revenue"].sum(), int(country_rest["orders"].sum()),
            int(country_rest["customers"].sum()),
        ]

    products = (
        df.assign(desc=df["description"].str.title())
        .groupby(["stock_code", "desc", "category"])
        .agg(revenue=("revenue", "sum"), units=("quantity", "sum"))
        .sort_values("revenue", ascending=False)
        .head(12)
        .reset_index()
    )

    if len(tx_week):
        wk = (
            tx_week.assign(week_start=tx_week["week_start"].dt.strftime("%Y-%m-%d"))
            .groupby("week_start")["revenue"].sum().reset_index()
        )
    else:
        wk = pd.DataFrame(columns=["week_start", "revenue"])

    weekday_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    weekday = (
        df.groupby(df["date"].dt.day_of_week)
        .agg(revenue=("revenue", "sum"), orders=("invoice", "nunique"))
        .reindex(range(7), fill_value=0)
    )
    weekday["day"] = weekday_names
    hour = df.groupby(df["invoice_date"].dt.hour).agg(revenue=("revenue", "sum")).reindex(range(24), fill_value=0)
    hour.index.name = "hour"
    hour = hour.reset_index()

    if cfg.is_demo:
        rev_2010 = float(df.loc[(df["date"] >= "2010-01-01") & (df["date"] < "2010-12-01"), "revenue"].sum())
        rev_2011 = float(df.loc[(df["date"] >= "2011-01-01") & (df["date"] < "2011-12-01"), "revenue"].sum())
        yoy = round((rev_2011 - rev_2010) / rev_2010 * 100.0, 2) if rev_2010 else 0.0
        yoy_window = "Jan-Nov 2011 vs Jan-Nov 2010"
    else:
        yoy, yoy_window = _generic_yoy(df)

    total_orders = int(df["invoice"].nunique())
    total_customers = int(df["customer_id"].dropna().nunique())
    identified = df.dropna(subset=["customer_id"])
    returning_share = (
        round(float((cf["frequency"] >= 2).mean() * 100.0), 2) if len(cf) else 0.0
    )

    summary = {
        "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "kpis": {
            "total_revenue": round(total_rev, 2),
            "total_orders": total_orders,
            "total_customers": total_customers,
            "total_products": int(df["stock_code"].nunique()),
            "total_units": int(df["quantity"].sum()),
            "avg_order_value": round(total_rev / total_orders, 2) if total_orders else 0.0,
            "avg_revenue_per_customer": (
                round(float(identified["revenue"].sum()) / total_customers, 2) if total_customers else 0.0
            ),
            "total_countries": int(df["country"].nunique()),
            "yoy_growth_pct": yoy,
            "yoy_window": yoy_window,
            "date_start": df["date"].min().strftime("%Y-%m-%d"),
            "date_end": df["date"].max().strftime("%Y-%m-%d"),
            "returning_customer_share_pct": returning_share,
        },
        "monthly": [
            {"month": r.month, "revenue": round(float(r.revenue), 2), "orders": int(r.orders),
             "customers": int(r.customers), "units": int(r.units)}
            for r in monthly.itertuples()
        ],
        "weekly_revenue": [
            {"week": r.week_start, "revenue": round(float(r.revenue), 2)} for r in wk.itertuples()
        ],
        "revenue_by_country": [
            {"country": name, "revenue": round(float(row.revenue), 2), "orders": int(row.orders),
             "customers": int(row.customers), "share_pct": pct(row.revenue, total_rev)}
            for name, row in country_top.iterrows()
        ],
        "revenue_by_category": [
            {"category": name, "revenue": round(float(row.revenue), 2), "units": int(row.units),
             "orders": int(row.orders), "share_pct": pct(row.revenue, total_rev)}
            for name, row in (
                df.groupby("category").agg(revenue=("revenue", "sum"), units=("quantity", "sum"),
                                           orders=("invoice", "nunique"))
                .sort_values("revenue", ascending=False)
            ).iterrows()
        ],
        "top_products": [
            {"stock_code": r.stock_code, "name": r.desc, "category": r.category,
             "revenue": round(float(r.revenue), 2), "units": int(r.units)}
            for r in products.itertuples()
        ],
        "revenue_by_weekday": [
            {"day": r.day, "revenue": round(float(r.revenue), 2), "orders": int(r.orders)}
            for r in weekday.itertuples()
        ],
        "revenue_by_hour": [
            {"hour": int(r.hour), "revenue": round(float(r.revenue), 2)} for r in hour.itertuples()
        ],
        "quality": q,
        "meta": {
            "currency": cfg.currency,
            "currency_symbol": cfg.currency_symbol,
            "category_mode": meta.get("category_mode"),
            "effective_outcome_months": meta.get("windows", {}).get("eff_outcome_months"),
        },
    }
    return summary


def build_manifest(counts: dict, cfg: PipelineConfig) -> dict:
    """Preliminary module manifest after step 1; elasticity is finalised in step 2."""
    has_customer = bool(cfg.is_demo or "customer_id" in cfg.mapped_fields or counts.get("has_customer_column"))
    weeks = int(counts.get("weeks_count", 0))
    rev_weeks = int(counts.get("weeks_with_revenue", 0))
    customers = int(counts.get("customers", 0))
    modeling = int(counts.get("modeling_customers", 0))
    churned = int(counts.get("churned_customers", 0))
    retained = int(counts.get("retained_customers", 0))
    eff_months = int(counts.get("effective_outcome_months", 12))
    span_months = int(counts.get("span_months", 0))

    forecast_warnings: list[str] = []
    if weeks < MIN_FORECAST_WEEKS:
        forecast = module_entry(
            False,
            f"Demand Forecast needs at least {MIN_FORECAST_WEEKS} complete weeks of sales history (found {weeks}).",
        )
    elif rev_weeks < MIN_FORECAST_WEEKS_WITH_REVENUE:
        forecast = module_entry(
            False,
            f"Demand Forecast needs at least {MIN_FORECAST_WEEKS_WITH_REVENUE} weeks with positive revenue (found {rev_weeks}).",
        )
    else:
        if weeks < 78:
            forecast_warnings.append(
                f"Short history: {weeks} weeks found, so the holdout uses 8 weeks instead of 12."
            )
        forecast = module_entry(True, warnings=forecast_warnings)

    if not has_customer or customers == 0:
        reason = (
            "Customer Segments needs a customer ID column with identified customers."
            if not has_customer
            else "No identified customers with orders were found — map a customer ID column with values."
        )
        segments = module_entry(False, reason)
        churn = module_entry(False, reason.replace("Customer Segments", "Churn & CLV"))
    else:
        if customers >= MIN_SEGMENT_CUSTOMERS:
            segments = module_entry(True)
        else:
            segments = module_entry(
                False, f"Customer Segments needs at least {MIN_SEGMENT_CUSTOMERS} identified customers (found {customers})."
            )
        churn_warnings: list[str] = []
        if span_months < 12 and not cfg.is_demo:
            churn = module_entry(
                False,
                f"Churn & CLV needs at least 12 months of sales history (found {span_months + 1} months).",
            )
        elif modeling == 0:
            churn = module_entry(False, "Churn & CLV needs enough customer history before the outcome window.")
        elif modeling < MIN_CHURN_MODELING_CUSTOMERS:
            churn = module_entry(
                False,
                f"Churn & CLV needs at least {MIN_CHURN_MODELING_CUSTOMERS} modelling customers (found {modeling}).",
            )
        elif churned < MIN_CHURN_CLASS_COUNT:
            churn = module_entry(
                False,
                f"Churn & CLV needs at least {MIN_CHURN_CLASS_COUNT} churned customers (found {churned}).",
            )
        elif retained < MIN_CHURN_CLASS_COUNT:
            churn = module_entry(
                False,
                f"Churn & CLV needs at least {MIN_CHURN_CLASS_COUNT} retained customers (found {retained}).",
            )
        else:
            if eff_months == 6:
                churn_warnings.append(
                    "Data spans less than 24 months, so churn and CLV use a 6-month outcome window."
                )
            churn = module_entry(True, warnings=churn_warnings)

    manifest = {
        "overview": module_entry(True),
        "forecast": forecast,
        "segments": segments,
        "churn_clv": churn,
        "elasticity": module_entry(True),  # replaced by step 2 after estimation
        "targeting": module_entry(
            bool(churn["available"]),
            None if churn["available"] else churn["reason"],
        ),
        "insights": module_entry(True),
        "assistant": module_entry(True),
    }
    return manifest


def _preview_rows(df: pd.DataFrame, n: int = 8) -> list[dict]:
    cols = ["invoice", "date", "description", "quantity", "price", "revenue",
            "customer_id", "country", "category"]
    out: list[dict] = []
    for _, r in df.head(n).iterrows():
        cid = r.get("customer_id")
        out.append({
            "invoice": str(r["invoice"]),
            "date": pd.Timestamp(r["date"]).strftime("%Y-%m-%d"),
            "description": str(r["description"]),
            "quantity": int(r["quantity"]),
            "price": round(float(r["price"]), 2),
            "revenue": round(float(r["revenue"]), 2),
            "customer_id": None if cid is None or pd.isna(cid) else int(cid),
            "country": str(r["country"]),
            "category": str(r["category"]),
        })
    return out


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def _noop_progress(stage: str, pct: int, message: str = "") -> None:
    return None


def prepare_data(
    raw: pd.DataFrame,
    cfg: PipelineConfig,
    out_dir: Path | None,
    norm_report: dict | None = None,
    progress=None,
    preview_only: bool = False,
) -> dict:
    """Clean ``raw``, build every analytics table and EDA summary.

    When ``out_dir`` is a path the processed tables + ``eda_summary.json`` +
    ``prepare_meta.json`` are written there.  When ``out_dir`` is ``None`` (upload
    preview), the same analysis runs in memory and the summary/manifest is returned
    without touching disk.
    """
    progress = progress or _noop_progress
    norm_report = norm_report or {}
    write = out_dir is not None
    if write:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

    progress("cleaning", 6, "Cleaning rows, returns and duplicate lines")
    if cfg.is_demo:
        df, q = _clean_demo(raw, cfg)
        category_mode = "classifier_demo"
    else:
        df, q = _clean_generic(raw, cfg, norm_report)
        category_mode = str(df["category_mode"].iloc[0]) if len(df) and "category_mode" in df.columns else "classifier_fallback"

    if df.empty:
        raise PipelineError("No valid sales rows remain after cleaning. Check the mapped date, quantity and price columns.")

    # ---- transactions -----------------------------------------------------
    tx_cols = [
        "invoice", "stock_code", "description", "quantity", "invoice_date",
        "price", "customer_id", "country", "revenue", "category",
    ]
    if write:
        tx = df[tx_cols].copy()
        tx.to_parquet(out_dir / "transactions.parquet", index=False)

    progress("features", 12, "Building weekly demand and customer feature tables")
    # ---- weekly demand per category (complete Monday-Sunday weeks only) ----
    week_min, week_max = full_week_bounds(df["date"].min(), df["date"].max())
    if week_min is not None and week_max is not None:
        tx_week = df.assign(
            week_start=df["date"] - pd.to_timedelta(df["date"].dt.day_of_week, unit="D")
        )
        tx_week = tx_week.loc[(tx_week["week_start"] >= week_min) & (tx_week["week_start"] <= week_max)].copy()
        weekly = (
            tx_week.groupby(["week_start", "category"], as_index=False)
            .agg(units=("quantity", "sum"), revenue=("revenue", "sum"), orders=("invoice", "nunique"))
            .sort_values(["week_start", "category"])
        )
    else:
        tx_week = pd.DataFrame(columns=["week_start", "category", "revenue", "quantity", "invoice"])
        weekly = pd.DataFrame(columns=["week_start", "category", "units", "revenue", "orders"])
    weeks_count = int(weekly["week_start"].nunique()) if len(weekly) else 0
    weeks_with_revenue = int(weekly.loc[weekly["revenue"] > 0, "week_start"].nunique()) if len(weekly) else 0
    if len(weekly):
        weekly_out = weekly.assign(week_start=pd.to_datetime(weekly["week_start"]).dt.strftime("%Y-%m-%d"))
    else:
        weekly_out = weekly
    if write:
        weekly_out.to_parquet(out_dir / "weekly_category.parquet", index=False)

    # ---- customers --------------------------------------------------------
    cust = df.dropna(subset=["customer_id"]).copy()
    if len(cust):
        cust["customer_id"] = cust["customer_id"].astype("int64")
    cf = _build_customer_features(df)
    if write:
        cf.to_parquet(out_dir / "customer_features.parquet", index=False)

    if write and "customer_ref" in cust.columns and len(cust):
        refs = (
            cust.loc[cust["customer_ref"].astype(str).str.strip() != "", ["customer_id", "customer_ref"]]
            .assign(customer_ref=lambda d: d["customer_ref"].astype(str).str.strip())
            .drop_duplicates("customer_id")
        )
        if len(refs):
            refs.to_parquet(out_dir / "customer_refs.parquet", index=False)

    cm, windows = _build_modeling(df, cust, cfg)
    if write:
        cm.to_parquet(out_dir / "customer_modeling.parquet", index=False)

    counts = {
        "rows_raw": q["rows_raw"],
        "rows_clean": q["rows_clean"],
        "customers": int(cf["customer_id"].nunique()) if len(cf) else 0,
        "modeling_customers": int(len(cm)),
        "churned_customers": int((cm["churn"] == 1).sum()) if len(cm) else 0,
        "retained_customers": int((cm["churn"] == 0).sum()) if len(cm) else 0,
        "weeks_count": weeks_count,
        "weeks_with_revenue": weeks_with_revenue,
        "span_months": int(month_span(df["date"].min(), df["date"].max())),
        "effective_outcome_months": windows["eff_outcome_months"],
        "has_customer_column": bool("customer_id" in cfg.mapped_fields),
    }
    manifest = build_manifest(counts, cfg)

    info = {
        "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "dataset": cfg.workspace_name,
        "dataset_label": cfg.dataset_label,
        "currency": cfg.currency,
        "currency_symbol": cfg.currency_symbol,
        "category_mode": category_mode,
        "categories": sorted(df["category"].unique().tolist()),
        "windows": windows,
        "counts": counts,
        "quality": q,
        "module_availability": manifest,
        "config": cfg.to_dict(),
    }
    if not write:
        info["preview_rows"] = _preview_rows(df, 8)
        info["date_start"] = df["date"].min().strftime("%Y-%m-%d")
        info["date_end"] = df["date"].max().strftime("%Y-%m-%d")
        return info

    meta_for_eda = {"category_mode": category_mode, "windows": windows}
    summary = _eda_summary(df, tx_week, cf, q, cfg, meta_for_eda)
    summary["quality"] = q
    summary["meta"].update({
        "dataset_name": cfg.workspace_name,
        "dataset_label": cfg.dataset_label,
        "module_availability": manifest,
        "windows": windows,
        "category_mode": category_mode,
    })
    (out_dir / "eda_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    info["eda_meta"] = summary["meta"]
    info["counts"] = counts
    info["quality"] = summary["quality"]
    atomic_write_json(out_dir / "prepare_meta.json", info)
    return info


def main() -> None:
    t0 = time.time()
    cfg = PipelineConfig()
    out = DEMO_PROCESSED
    out.mkdir(parents=True, exist_ok=True)
    print("Loading raw workbook ...")
    raw = load_demo_raw()
    info = prepare_data(raw, cfg, out)
    q = info["quality"]
    print(f"Cleaned: {q['rows_clean']:,} rows | {info['counts']['customers']:,} customers | "
          f"{len(info['categories'])} categories | {info['counts']['weeks_count']} complete weeks")
    print(f"Wrote processed tables + eda_summary.json in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
