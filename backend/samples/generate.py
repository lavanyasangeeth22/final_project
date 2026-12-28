"""Deterministic synthetic order-export generator used by the bundled samples.

Everything is driven by fixed numpy seeds and a compact spec per vertical, so the
same rows are produced on every machine and every run.  The output looks like a
typical e-commerce order export (one row per order line with some returns,
duplicates and a few anonymous rows) and exercises every Phase 1 behaviour:

* 60+ weeks of history (grocery has 114 weeks so churn/CLV gets the 12-month
  outcome window; fashion has 86 weeks and gets the 6-month window; kiosk has 72
  weeks and no customer IDs).
* Within-product price variation over time so price elasticity is estimable.
* Price-responsive demand (item selection weights fall as price rises).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

RAW_COLUMNS = [
    "order_id", "order_date", "product_name", "sku", "category",
    "units", "unit_price", "customer_id", "country", "is_return",
]

BASE_MAPPING: dict[str, str | None] = {
    "invoice": "order_id",
    "invoice_date": "order_date",
    "description": "product_name",
    "quantity": "units",
    "price": "unit_price",
    "revenue": None,
    "stock_code": "sku",
    "category": "category",
    "customer_id": "customer_id",
    "country": "country",
    "is_return": "is_return",
}


# ---------------------------------------------------------------------------
# Specs
# ---------------------------------------------------------------------------
def _mk_skus(category: str, items: list[tuple[str, float, float]], prefix: str, start: int = 0) -> list[tuple[str, str, str, float, float]]:
    return [
        (f"{prefix}{start + i + 1:03d}", f"{category} - {name}", category, float(price), float(weight))
        for i, (name, price, weight) in enumerate(items)
    ]


def _grocery_skus() -> list[tuple[str, str, str, float, float]]:
    fresh = [
        ("Bananas 1kg", 1.35, 9), ("Apples 1kg", 2.20, 8), ("Avocados 4-pack", 3.40, 7), ("Tomatoes 500g", 1.80, 8),
        ("Salad Mix 200g", 1.90, 6), ("Carrots 1kg", 1.10, 7), ("Strawberries 400g", 3.60, 6), ("Blueberries 250g", 2.90, 5),
        ("Peppers 3-pack", 2.40, 6), ("Onions 1kg", 1.20, 6), ("Potatoes 2kg", 1.95, 7), ("Citrus Mix 1kg", 3.10, 5),
        ("Mushrooms 300g", 1.85, 5), ("Fresh Herbs Pot", 1.65, 5),
    ]
    dairy = [
        ("Whole Milk 2L", 2.15, 9), ("Semi-Skimmed Milk 2L", 2.10, 8), ("Free-Range Eggs 12", 4.20, 8), ("Greek Yogurt 500g", 3.30, 7),
        ("Cheddar 350g", 4.80, 6), ("Butter 250g", 2.60, 6), ("Cream Cheese 200g", 2.25, 5), ("Oat Milk 1L", 2.40, 5),
        ("Mozzarella 125g", 1.95, 5), ("Cottage Cheese 300g", 2.10, 5), ("Double Cream 300ml", 2.30, 5), ("Kefir 500ml", 2.75, 4),
        ("Halloumi 225g", 3.55, 4), ("Goat Cheese 120g", 3.10, 4),
    ]
    bakery = [
        ("Sourdough Loaf", 3.80, 7), ("Wholemeal Bread", 2.30, 8), ("Croissants 4-pack", 3.20, 7), ("Bagels 5-pack", 2.90, 6),
        ("Baguette", 1.65, 7), ("Seeded Rolls 6-pack", 2.40, 6), ("Cinnamon Buns 4-pack", 3.90, 5), ("Pitta Bread 6-pack", 1.70, 5),
        ("Rye Bread", 3.10, 4), ("Brioche Loaf", 3.60, 4), ("Focaccia", 3.40, 4), ("Muffins 4-pack", 3.30, 4),
        ("Wraps 8-pack", 2.10, 5), ("Brownie Box", 4.20, 4),
    ]
    pantry = [
        ("Pasta Fusilli 500g", 1.45, 8), ("Basmati Rice 1kg", 2.90, 7), ("Chopped Tomatoes 400g", 0.95, 9), ("Olive Oil 500ml", 5.80, 6),
        ("Baked Beans 415g", 1.20, 8), ("Peanut Butter 340g", 2.60, 6), ("Red Lentils 500g", 1.75, 5), ("Passata 700g", 1.85, 6),
        ("Granola 500g", 3.40, 5), ("Honey 340g", 4.10, 4), ("Coffee Beans 1kg", 14.50, 4), ("Dark Chocolate 200g", 2.75, 5),
        ("Tinned Tuna 4-pack", 4.80, 5), ("Stock Cubes 12-pack", 1.60, 5),
    ]
    beverages = [
        ("Sparkling Water 6x1.5L", 3.60, 7), ("Orange Juice 1L", 2.60, 7), ("Apple Juice 1L", 2.40, 6), ("Cola 2L", 2.20, 6),
        ("Still Water 6x1.5L", 2.90, 7), ("Energy Drink 4x250ml", 4.20, 5), ("Iced Tea 1L", 1.95, 5), ("Ginger Beer 4x330ml", 4.40, 4),
        ("Coconut Water 1L", 3.20, 4), ("Tomato Juice 1L", 2.10, 4), ("Lemonade 2L", 1.90, 5), ("Cold Brew Coffee 750ml", 4.60, 4),
        ("Tonic Water 4x200ml", 3.10, 4), ("Kids Smoothie 4-pack", 3.40, 4),
    ]
    skus: list[tuple[str, str, str, float, float]] = []
    for cat, items in (("Fresh Produce", fresh), ("Dairy & Eggs", dairy), ("Bakery", bakery), ("Pantry", pantry), ("Beverages", beverages)):
        skus += _mk_skus(cat, items, "GRC", start=len(skus))
    return skus


def _fashion_skus() -> list[tuple[str, str, str, float, float]]:
    tops = [
        ("Organic Cotton Tee", 28.0, 9), ("Oversized Hoodie", 68.0, 7), ("Oxford Shirt", 54.0, 6), ("Ribbed Tank", 24.0, 7),
        ("Merino Crewneck", 88.0, 5), ("Linen Camp Shirt", 62.0, 5), ("Boxy Crop Tee", 30.0, 6), ("Flannel Overshirt", 74.0, 5),
        ("Pima Polo", 48.0, 5), ("Waffle Long Sleeve", 42.0, 6), ("Graphic Tee", 32.0, 7), ("Silk Blouse", 96.0, 4),
        ("Cashmere Blend Sweater", 138.0, 3), ("Zip Fleece", 58.0, 6),
    ]
    bottoms = [
        ("Straight Leg Jeans", 78.0, 8), ("Relaxed Chinos", 64.0, 7), ("Pleated Trouser", 82.0, 5), ("Cargo Pants", 72.0, 6),
        ("Denim Shorts", 44.0, 6), ("Linen Shorts", 38.0, 6), ("Wide Leg Jeans", 88.0, 6), ("Sweatpants", 56.0, 7),
        ("Corduroy Pants", 76.0, 4), ("Tailored Shorts", 48.0, 4), ("Slim Jeans", 74.0, 6), ("Utility Skirt", 52.0, 5),
        ("Midi Skirt", 58.0, 5), ("Track Pants", 62.0, 5),
    ]
    outerwear = [
        ("Quilted Jacket", 148.0, 6), ("Wool Overcoat", 238.0, 3), ("Denim Jacket", 98.0, 6), ("Bomber Jacket", 128.0, 5),
        ("Rain Shell", 118.0, 5), ("Puffer Vest", 84.0, 5), ("Trench Coat", 218.0, 3), ("Fleece Jacket", 78.0, 6),
        ("Leather Biker Jacket", 288.0, 2), ("Parka", 198.0, 3), ("Harrington Jacket", 112.0, 4), ("Cardigan Coat", 134.0, 4),
        ("Windbreaker", 88.0, 5), ("Shearling Coat", 268.0, 2),
    ]
    accessories = [
        ("Canvas Tote", 26.0, 8), ("Leather Belt", 38.0, 6), ("Wool Beanie", 22.0, 7), ("Baseball Cap", 24.0, 7),
        ("Merino Scarf", 46.0, 5), ("Card Holder", 32.0, 5), ("Crossbody Bag", 78.0, 5), ("Sunglasses", 54.0, 5),
        ("Crew Socks 3-pack", 18.0, 8), ("Silk Neck Scarf", 42.0, 4), ("Weekender Bag", 128.0, 3), ("Silver Hoops", 36.0, 5),
        ("Canvas Sneaker Cleaner Kit", 16.0, 5), ("Travel Organizer", 44.0, 4),
    ]
    skus: list[tuple[str, str, str, float, float]] = []
    for cat, items in (("Tops", tops), ("Bottoms", bottoms), ("Outerwear", outerwear), ("Accessories", accessories)):
        skus += _mk_skus(cat, items, "FSH", start=len(skus))
    return skus


def _kiosk_skus() -> list[tuple[str, str, str, float, float]]:
    hot = [
        ("Flat White", 3.10, 10), ("Latte", 3.30, 9), ("Cappuccino", 3.20, 8), ("Americano", 2.70, 9), ("Espresso", 2.20, 7),
        ("Mocha", 3.60, 6), ("Hot Chocolate", 3.00, 7), ("Chai Latte", 3.40, 6), ("English Breakfast Tea", 2.10, 8), ("Peppermint Tea", 2.10, 6),
    ]
    snacks = [
        ("Croissant", 2.20, 9), ("Pain au Chocolat", 2.40, 8), ("Cheese Toastie", 4.20, 6), ("Ham Baguette", 4.60, 6), ("Fruit Pot", 3.20, 6),
        ("Granola Bar", 1.90, 8), ("Crisps", 1.50, 8), ("Chocolate Brownie", 2.60, 7), ("Cookie", 1.80, 8), ("Sausage Roll", 3.20, 7),
    ]
    skus: list[tuple[str, str, str, float, float]] = []
    for cat, items in (("Hot Drinks", hot), ("Food & Snacks", snacks)):
        skus += _mk_skus(cat, items, "KSK", start=len(skus))
    return skus


@dataclass
class SampleSpec:
    key: str
    name: str
    vertical: str
    description: str
    dataset_label: str
    currency: str
    currency_symbol: str
    seed: int
    start: str
    n_weeks: int
    skus: list[tuple[str, str, str, float, float]]
    true_elasticity: dict[str, float]
    has_customers: bool = True
    n_customers: int = 0
    archetypes: list[tuple[str, float, float, float, tuple[int, int] | None]] = field(default_factory=list)
    acq_span_weeks: int = 30
    countries: list[tuple[str, float]] = field(default_factory=lambda: [("United Kingdom", 1.0)])
    invoice_prefix: str = "RP"
    customer_prefix: int = 50000
    season_amp: float = 0.14
    season_phase: float = 8.0
    holiday_boost: float = 0.16
    january_dip: float = 0.0
    weekly_growth: float = 0.002
    category_trend: dict[str, float] = field(default_factory=dict)
    return_rate: float = 0.018
    dup_rate: float = 0.01
    anon_rate: float = 0.025
    base_units: float = 15.0
    default_margin_pct: float = 35.0
    forecast_horizon_weeks: int = 8
    outcome_months: int = 12
    highlights: list[str] = field(default_factory=list)
    mapping: dict[str, str | None] = field(default_factory=lambda: dict(BASE_MAPPING))

    def preset_config(self) -> dict[str, Any]:
        return {
            "currency": self.currency,
            "default_margin_pct": self.default_margin_pct,
            "forecast_horizon_weeks": self.forecast_horizon_weeks,
            "outcome_months": self.outcome_months,
            "remove_exact_duplicates": True,
            "return_prefix": "",
            "category_mode": "mapped",
            "default_horizon_weeks": 4.0,
        }


def _all_specs() -> dict[str, SampleSpec]:
    grocery = SampleSpec(
        key="grocery-growth",
        name="Northside Grocer (synthetic)",
        vertical="Grocery & fresh",
        description=(
            "Neighbourhood grocer with 114 weeks of weekly baskets, 420 loyalty customers and "
            "five fresh/pantry categories. Long enough for the 12-month churn outcome window."
        ),
        dataset_label="Northside Grocer - synthetic sample",
        currency="GBP", currency_symbol="£", seed=20260101, start="2024-01-01", n_weeks=114,
        skus=_grocery_skus(),
        true_elasticity={"Fresh Produce": -1.75, "Dairy & Eggs": -1.45, "Bakery": -1.65, "Pantry": -2.10, "Beverages": -1.55},
        n_customers=420,
        archetypes=[
            ("loyal", 0.34, 0.55, 0.0022, None),
            ("regular", 0.36, 0.22, 0.0065, None),
            ("occasional", 0.20, 0.065, 0.018, None),
            ("lapsed", 0.10, 0.30, 0.0, (8, 22)),
        ],
        acq_span_weeks=34,
        countries=[("United Kingdom", 0.82), ("Ireland", 0.08), ("France", 0.05), ("Germany", 0.03), ("Netherlands", 0.02)],
        invoice_prefix="GRC", customer_prefix=710000,
        season_amp=0.13, holiday_boost=0.20, weekly_growth=0.0021,
        category_trend={"Fresh Produce": 0.0016, "Dairy & Eggs": 0.0010, "Bakery": 0.0018, "Pantry": 0.0022, "Beverages": 0.0026},
        return_rate=0.016, dup_rate=0.009, anon_rate=0.03,
        default_margin_pct=32.0, forecast_horizon_weeks=8, outcome_months=12,
        highlights=["12-month outcome window", "GBP pricing", "All modules available"],
    )
    fashion = SampleSpec(
        key="fashion-dtc",
        name="Loom & Thread (synthetic)",
        vertical="Fashion DTC",
        description=(
            "Direct-to-consumer apparel brand with 86 weeks of orders, 340 customers, USD prices and "
            "strong seasonal outerwear demand. Short history switches churn/CLV to a 6-month window."
        ),
        dataset_label="Loom & Thread - synthetic sample",
        currency="USD", currency_symbol="$", seed=20260202, start="2024-09-02", n_weeks=86,
        skus=_fashion_skus(),
        true_elasticity={"Tops": -1.55, "Bottoms": -1.70, "Outerwear": -2.05, "Accessories": -1.35},
        n_customers=340,
        archetypes=[
            ("loyal", 0.32, 0.42, 0.0030, None),
            ("regular", 0.38, 0.155, 0.0075, None),
            ("occasional", 0.21, 0.038, 0.020, None),
            ("lapsed", 0.09, 0.25, 0.0, (6, 18)),
        ],
        acq_span_weeks=28,
        countries=[("United States", 0.80), ("Canada", 0.12), ("United Kingdom", 0.08)],
        invoice_prefix="FSH", customer_prefix=820000,
        season_amp=0.12, season_phase=1.0, holiday_boost=0.26, january_dip=0.10, weekly_growth=0.0032,
        category_trend={"Tops": 0.0020, "Bottoms": 0.0022, "Outerwear": 0.0030, "Accessories": 0.0028},
        return_rate=0.045, dup_rate=0.010, anon_rate=0.025,
        default_margin_pct=55.0, forecast_horizon_weeks=10, outcome_months=12,
        highlights=["6-month churn window (short history)", "USD pricing", "10-week forecast horizon"],
    )
    kiosk = SampleSpec(
        key="kiosk-no-customers",
        name="Platform 9 Coffee Kiosk (synthetic)",
        vertical="Cafe kiosk (anonymous sales)",
        description=(
            "Small coffee kiosk with 72 weeks of anonymous item-level sales. No customer IDs: overview, "
            "forecast and pricing work, while segments, churn and targeting explain why they are unavailable."
        ),
        dataset_label="Platform 9 Coffee Kiosk - synthetic sample",
        currency="GBP", currency_symbol="£", seed=20260303, start="2024-10-07", n_weeks=72,
        skus=_kiosk_skus(),
        true_elasticity={"Hot Drinks": -1.30, "Food & Snacks": -1.85},
        has_customers=False, n_customers=0, archetypes=[], acq_span_weeks=0,
        countries=[("United Kingdom", 1.0)],
        invoice_prefix="KSK", customer_prefix=0,
        season_amp=0.16, season_phase=10.0, holiday_boost=0.10, weekly_growth=0.0015,
        category_trend={"Hot Drinks": 0.0018, "Food & Snacks": 0.0024},
        return_rate=0.006, dup_rate=0.010, anon_rate=0.0, base_units=18.0,
        default_margin_pct=60.0, forecast_horizon_weeks=6, outcome_months=12,
        highlights=["No customer IDs: segments, churn & targeting unavailable", "8-week holdout (72 weeks history)"],
    )
    kiosk.mapping = {**BASE_MAPPING, "customer_id": None}
    return {s.key: s for s in (grocery, fashion, kiosk)}


_SPECS = _all_specs()
SAMPLE_PRESETS: dict[str, dict[str, Any]] = {
    sid: {
        "name": s.name,
        "vertical": s.vertical,
        "description": s.description,
        "dataset_label": s.dataset_label,
        "currency": s.currency,
        "currency_symbol": s.currency_symbol,
        "start": s.start,
        "n_weeks": s.n_weeks,
        "n_customers": s.n_customers,
        "has_customers": s.has_customers,
        "skus": s.skus,
        "mapping": dict(s.mapping),
        "config": s.preset_config(),
        "highlights": list(s.highlights),
    }
    for sid, s in _SPECS.items()
}

_RAW_CACHE: dict[str, pd.DataFrame] = {}


def _season_multiplier(spec: SampleSpec, weeks: list[pd.Timestamp], week_idx: int) -> float:
    d = weeks[week_idx]
    woy = int(d.isocalendar().week)
    m = 1.0 + spec.season_amp * float(np.sin(2 * np.pi * (woy + spec.season_phase) / 52.0))
    if d.month in (11, 12):
        m *= 1.0 + spec.holiday_boost
    if spec.january_dip and d.month == 1:
        m *= 1.0 - spec.january_dip
    m *= (1.0 + spec.weekly_growth) ** week_idx
    return max(0.35, m)


def build_sample(sample_id: str) -> pd.DataFrame:
    """Generate the raw order-export DataFrame for a sample (cached in memory)."""
    if sample_id in _RAW_CACHE:
        return _RAW_CACHE[sample_id].copy(deep=True)
    if sample_id not in _SPECS:
        raise KeyError(sample_id)
    spec = _SPECS[sample_id]
    rng = np.random.default_rng(spec.seed)
    start = pd.Timestamp(spec.start)
    weeks = [start + pd.Timedelta(days=7 * i) for i in range(spec.n_weeks)]
    skus = spec.skus
    n_sku = len(skus)
    sku_cat = [s[2] for s in skus]
    sku_price0 = np.array([s[3] for s in skus], dtype=float)
    sku_weight = np.array([s[4] for s in skus], dtype=float)
    sku_elast = np.array([spec.true_elasticity[s[2]] for s in skus], dtype=float)

    # ---- weekly price paths per SKU (mean-reverting promo/inflation changes) --
    mult = np.ones((spec.n_weeks, n_sku), dtype=float)
    for w in range(1, spec.n_weeks):
        prev = mult[w - 1]
        shock = np.where(rng.random(n_sku) < 0.24, rng.normal(0.0, 0.072, n_sku), 0.0)
        mult[w] = np.clip(prev + 0.14 * (1.0 - prev) + shock, 0.70, 1.40)
    prices = np.round(sku_price0[None, :] * mult, 2)

    season = np.array([_season_multiplier(spec, weeks, w) for w in range(spec.n_weeks)])
    cat_trend = np.array([(1.0 + spec.category_trend.get(c, 0.0)) ** np.arange(spec.n_weeks) for c in sku_cat]).T  # (W, SKU)

    rows: list[dict[str, Any]] = []
    invoice_seq = 0

    def add_line(week_idx: int, cu: str | None, country: str, sku_idx: int, units: int, invoice: str, hour: int, minute: int, second: int) -> None:
        day = weeks[week_idx] + pd.Timedelta(days=int(rng.integers(0, 7)))
        ts = day + pd.Timedelta(hours=hour, minutes=minute, seconds=second)
        rows.append({
            "order_id": invoice,
            "order_date": ts.strftime("%Y-%m-%d %H:%M:%S"),
            "product_name": skus[sku_idx][1],
            "sku": skus[sku_idx][0],
            "category": skus[sku_idx][2],
            "units": int(units),
            "unit_price": float(prices[week_idx, sku_idx]),
            "customer_id": cu if cu is not None else "",
            "country": country,
            "is_return": "False",
        })

    if not spec.has_customers:
        for w in range(spec.n_weeks):
            # two ordering moments per week (morning + lunch) -> two invoices
            for slot, (lo, hi) in enumerate(((7, 11), (11, 16))):
                invoice_seq += 1
                inv = f"{spec.invoice_prefix}-{invoice_seq:06d}"
                base_w = (sku_weight * (mult[w] ** sku_elast) * cat_trend[w]).astype(float)
                base_w = base_w / base_w.sum()
                for i in range(n_sku):
                    expected = spec.base_units * 0.5 * season[w] * (base_w[i] * n_sku) * rng.gamma(2.0, 0.5)
                    units = int(rng.poisson(max(0.3, expected)))
                    if units <= 0:
                        continue
                    add_line(
                        w, None, spec.countries[0][0], i, units, inv,
                        int(rng.integers(lo, hi + 1)), int(rng.integers(0, 60)), int(rng.integers(0, 60)),
                    )
    else:
        # ---- customer population --------------------------------------------
        names = [a[0] for a in spec.archetypes]
        shares = np.array([a[1] for a in spec.archetypes], dtype=float)
        shares = shares / shares.sum()
        arch_idx = rng.choice(len(names), size=spec.n_customers, p=shares)
        cust_countries = [c for c, _ in spec.countries]
        country_p = np.array([p for _, p in spec.countries], dtype=float)
        country_p = country_p / country_p.sum()
        acq = np.clip((rng.beta(1.15, 2.6, spec.n_customers) * spec.acq_span_weeks).astype(int), 0, spec.acq_span_weeks)
        cust = []
        for c in range(spec.n_customers):
            arch = spec.archetypes[int(arch_idx[c])]
            _, _, p_order, hazard, fixed_life = arch
            if fixed_life is not None:
                stop = int(acq[c]) + int(rng.integers(fixed_life[0], fixed_life[1] + 1))
            elif hazard > 0:
                life = int(rng.geometric(hazard))
                stop = int(acq[c]) + life if life < spec.n_weeks * 2 else 10 ** 6
            else:
                stop = 10 ** 6
            cust.append({
                "id": str(spec.customer_prefix + c + 1),
                "country": str(rng.choice(cust_countries, p=country_p)),
                "acq": int(acq[c]),
                "stop": int(stop),
                "p": float(p_order),
                "arch": arch[0],
            })

        # Track recently bought SKUs lightly for realistic multi-line baskets
        for w in range(spec.n_weeks):
            w_weights = (sku_weight * (mult[w] ** sku_elast) * cat_trend[w]).astype(float)
            order_weights = w_weights / w_weights.sum()
            active_slots = []
            for c in cust:
                if c["acq"] <= w < c["stop"] and rng.random() < c["p"] * season[w]:
                    active_slots.append(c)
            # shuffle so invoice numbering is not grouped by customer
            for j in range(len(active_slots) - 1, 0, -1):
                k = int(rng.integers(0, j + 1))
                active_slots[j], active_slots[k] = active_slots[k], active_slots[j]
            for c in active_slots:
                invoice_seq += 1
                inv = f"{spec.invoice_prefix}-{invoice_seq:06d}"
                n_lines = 1 + int(rng.poisson(0.9)) if c["arch"] != "lapsed" else 1
                n_lines = max(1, min(4, n_lines))
                chosen = rng.choice(n_sku, size=min(n_lines, n_sku), replace=False, p=order_weights)
                hour = int(np.clip(rng.normal(15.0, 3.6), 7, 22))
                minute = int(rng.integers(0, 60))
                second = int(rng.integers(0, 60))
                anon = rng.random() < spec.anon_rate
                for si in chosen:
                    units = 1 + int(rng.geometric(0.42))
                    units = min(units, 8)
                    add_line(w, None if anon else c["id"], c["country"], int(si), units, inv, hour, minute, second)

    if not rows:
        raise RuntimeError(f"Sample {sample_id} generated no rows")
    df = pd.DataFrame(rows, columns=RAW_COLUMNS)

    # ---- returns (explicit flag + negative quantity) -------------------------
    n = len(df)
    if spec.return_rate > 0:
        ret_idx = rng.choice(n, size=max(1, int(round(n * spec.return_rate))), replace=False)
        df.loc[ret_idx, "is_return"] = "True"
        df.loc[ret_idx, "units"] = -df.loc[ret_idx, "units"].astype(int)
    # ---- exact duplicate rows -------------------------------------------------
    if spec.dup_rate > 0:
        dup_idx = rng.choice(n, size=max(1, int(round(n * spec.dup_rate))), replace=True)
        df = pd.concat([df, df.iloc[dup_idx]], ignore_index=True)
    df = df.sample(frac=1.0, random_state=spec.seed + 7).reset_index(drop=True)
    _RAW_CACHE[sample_id] = df.copy(deep=True)
    return df
