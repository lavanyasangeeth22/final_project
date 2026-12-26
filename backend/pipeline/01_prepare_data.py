"""RetailPulse - Step 3: data preparation pipeline.

Input : data/raw/online_retail_II.xlsx  (UCI Online Retail II, 2 sheets)
Output: data/processed/transactions.parquet
        data/processed/weekly_category.parquet
        data/processed/customer_features.parquet      (full-period RFM per customer)
        data/processed/customer_modeling.parquet      (cutoff features + churn + future spend)
        data/processed/eda_summary.json               (KPIs + chart series for the dashboard)

Run: .venv\\Scripts\\python.exe backend\\pipeline\\01_prepare_data.py
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "online_retail_II.xlsx"
OUT = ROOT / "data" / "processed"
OUT.mkdir(parents=True, exist_ok=True)

CUTOFF = pd.Timestamp("2010-12-01")
OUTCOME_END = pd.Timestamp("2011-12-01")

# ---------------------------------------------------------------------------
# Category rules: derived from product description keywords (heuristic).
# The raw dataset has no category column. First matching rule wins.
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


def main() -> None:
    t0 = time.time()
    print("Loading raw workbook ...")
    sheets = pd.read_excel(RAW, sheet_name=None, engine="calamine")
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

    q: dict[str, int] = {}
    q["rows_raw"] = int(len(df))

    # 1) exact duplicates
    before = len(df)
    df = df.loc[~df.duplicated()].copy()
    q["duplicates_removed"] = int(before - len(df))

    # 2) invalid dates
    before = len(df)
    df["invoice_date"] = pd.to_datetime(df["invoice_date"], errors="coerce")
    df = df.loc[df["invoice_date"].notna()].copy()
    q["invalid_date_removed"] = int(before - len(df))

    # 3) cancelled invoices
    before = len(df)
    cancelled = df["invoice"].str.upper().str.startswith("C")
    df = df.loc[~cancelled].copy()
    q["cancelled_removed"] = int(before - len(df))

    # 4) non-product rows (POST, DOT, M, ADJUST, bank charges, ...)
    before = len(df)
    non_product = ~df["stock_code"].str[0].str.isdigit()
    df = df.loc[~non_product].copy()
    q["non_product_removed"] = int(before - len(df))

    # 5) non-positive quantity / price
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

    # 6) derive category from description keywords
    desc_upper = df["description"].str.upper()
    uniq = pd.Series(desc_upper.unique())
    mapping = {d: classify(d) for d in uniq}
    df["category"] = desc_upper.map(mapping).fillna("Other")

    print(f"Cleaned: {q['rows_clean']:,} rows | revenue = {df['revenue'].sum():,.2f} | "
          f"{df['invoice'].nunique():,} orders | {df['customer_id'].dropna().nunique():,} customers")
    print("Category revenue share:")
    cat_stats = df.groupby("category").agg(
        revenue=("revenue", "sum"), units=("quantity", "sum"), orders=("invoice", "nunique")
    ).sort_values("revenue", ascending=False)
    total_rev = float(df["revenue"].sum())
    cat_stats["share_pct"] = (cat_stats["revenue"] / total_rev * 100).round(2)
    print(cat_stats.round(0).to_string())
    other_top = (
        df.loc[df["category"] == "Other"]
        .assign(d=lambda d: d["description"].str.upper())
        .groupby("d")["revenue"].sum().sort_values(ascending=False).head(10)
    )
    print("Top 'Other' descriptions by revenue:")
    print(other_top.round(0).to_string())

    # ------------------------------------------------------------------
    # Save transaction-level table
    # ------------------------------------------------------------------
    tx = df[[
        "invoice", "stock_code", "description", "quantity", "invoice_date",
        "price", "customer_id", "country", "revenue", "category",
    ]].copy()
    tx.to_parquet(OUT / "transactions.parquet", index=False)

    # ------------------------------------------------------------------
    # Weekly demand per category (Monday week start, full weeks only)
    # ------------------------------------------------------------------
    tx_week = df.copy()
    tx_week["week_start"] = tx_week["date"] - pd.to_timedelta(tx_week["date"].dt.weekday, unit="D")
    week_min, week_max = pd.Timestamp("2009-12-07"), pd.Timestamp("2011-11-28")
    tx_week = tx_week.loc[(tx_week["week_start"] >= week_min) & (tx_week["week_start"] <= week_max)]
    weekly = (
        tx_week.groupby(["week_start", "category"], as_index=False)
        .agg(units=("quantity", "sum"), revenue=("revenue", "sum"), orders=("invoice", "nunique"))
        .sort_values(["week_start", "category"])
    )
    weekly["week_start"] = weekly["week_start"].dt.strftime("%Y-%m-%d")
    weekly.to_parquet(OUT / "weekly_category.parquet", index=False)
    n_weeks = tx_week["week_start"].nunique()
    print(f"Weekly table: {len(weekly):,} rows | {n_weeks} full weeks | "
          f"{weekly['week_start'].min()} -> {weekly['week_start'].max()}")

    # ------------------------------------------------------------------
    # Customer features (full-period RFM, snapshot = day after last invoice)
    # ------------------------------------------------------------------
    cust = df.dropna(subset=["customer_id"]).copy()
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
    cf.to_parquet(OUT / "customer_features.parquet", index=False)
    print(f"Customer features: {len(cf):,} customers | snapshot {snapshot.date()}")

    # ------------------------------------------------------------------
    # Churn / CLV modeling table: features before CUTOFF, outcome after
    # ------------------------------------------------------------------
    hist = cust.loc[cust["date"] < CUTOFF]
    fut = cust.loc[(cust["date"] >= CUTOFF) & (cust["date"] < OUTCOME_END)]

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
    cm["recency_days"] = (CUTOFF - cm["last_purchase"]).dt.days
    cm["tenure_days"] = (CUTOFF - cm["first_purchase"]).dt.days
    cm["avg_order_value"] = cm["monetary"] / cm["frequency"]
    cm["avg_basket_units"] = cm["total_units"] / cm["frequency"]
    cm["avg_days_between_orders"] = cm["tenure_days"] / cm["frequency"]

    # activity in the 90 days before cutoff
    win90 = hist.loc[hist["date"] >= CUTOFF - pd.Timedelta(days=90)]
    g90 = win90.groupby("customer_id")
    cm["orders_last_90d"] = g90["invoice"].nunique().reindex(cm.index).fillna(0)
    cm["spend_last_90d"] = g90["revenue"].sum().reindex(cm.index).fillna(0.0)
    cm["active_months"] = hist.groupby("customer_id")["ym"].nunique()

    fg = fut.groupby("customer_id")
    outcome = pd.DataFrame({
        "future_orders_12m": fg["invoice"].nunique(),
        "future_spend_12m": fg["revenue"].sum(),
    })
    cm = cm.join(outcome, how="left")
    cm["future_orders_12m"] = cm["future_orders_12m"].fillna(0).astype(int)
    cm["future_spend_12m"] = cm["future_spend_12m"].fillna(0.0).round(2)
    cm["churn"] = (cm["future_orders_12m"] == 0).astype(int)
    cm["is_uk"] = (cm["country"] == "United Kingdom").astype(int)
    cm = cm.reset_index()
    cm = cm.drop(columns=["first_purchase", "last_purchase"])
    cm.to_parquet(OUT / "customer_modeling.parquet", index=False)
    print(f"Modeling table: {len(cm):,} customers active before {CUTOFF.date()} | "
          f"churn rate = {cm['churn'].mean() * 100:.1f}% | "
          f"avg future 12m spend = {cm.loc[cm['churn'] == 0, 'future_spend_12m'].mean():,.0f}")

    # ------------------------------------------------------------------
    # Dashboard EDA summary JSON
    # ------------------------------------------------------------------
    txm = df.assign(month=df["date"].dt.strftime("%Y-%m"))
    monthly = (
        txm.groupby("month")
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

    wk = (
        tx_week.assign(week_start=tx_week["week_start"].dt.strftime("%Y-%m-%d"))
        .groupby("week_start")["revenue"].sum().reset_index()
    )
    weekday_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    weekday = (
        df.groupby(df["date"].dt.weekday)
        .agg(revenue=("revenue", "sum"), orders=("invoice", "nunique"))
        .reindex(range(7), fill_value=0)
    )
    weekday["day"] = weekday_names
    hour = df.groupby(df["invoice_date"].dt.hour).agg(revenue=("revenue", "sum")).reindex(range(24), fill_value=0)
    hour.index.name = "hour"
    hour = hour.reset_index()

    # YoY growth on complete Jan-Nov windows in both years
    rev_2010 = float(df.loc[(df["date"] >= "2010-01-01") & (df["date"] < "2010-12-01"), "revenue"].sum())
    rev_2011 = float(df.loc[(df["date"] >= "2011-01-01") & (df["date"] < "2011-12-01"), "revenue"].sum())

    total_orders = int(df["invoice"].nunique())
    total_customers = int(df["customer_id"].dropna().nunique())
    identified = df.dropna(subset=["customer_id"])

    summary = {
        "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "kpis": {
            "total_revenue": round(total_rev, 2),
            "total_orders": total_orders,
            "total_customers": total_customers,
            "total_products": int(df["stock_code"].nunique()),
            "total_units": int(df["quantity"].sum()),
            "avg_order_value": round(total_rev / total_orders, 2),
            "avg_revenue_per_customer": round(float(identified["revenue"].sum()) / total_customers, 2),
            "total_countries": int(df["country"].nunique()),
            "yoy_growth_pct": round((rev_2011 - rev_2010) / rev_2010 * 100.0, 2),
            "yoy_window": "Jan-Nov 2011 vs Jan-Nov 2010",
            "date_start": df["date"].min().strftime("%Y-%m-%d"),
            "date_end": df["date"].max().strftime("%Y-%m-%d"),
            "returning_customer_share_pct": round(
                float((cf["frequency"] >= 2).mean() * 100.0), 2
            ),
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
             "orders": int(row.orders), "share_pct": float(row.share_pct)}
            for name, row in cat_stats.iterrows()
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
    }
    with open(OUT / "eda_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(f"Wrote eda_summary.json ({(OUT / 'eda_summary.json').stat().st_size / 1024:.1f} KB)")
    print("Quality report:", json.dumps(q, indent=2))
    print(f"Done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
