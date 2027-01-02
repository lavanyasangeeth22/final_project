import { useSyncExternalStore } from "react";

/* --------------------------------------------------------------------------
   Currency-aware formatting
   The active workspace sets the display currency (code + symbol) through
   setActiveCurrency.  Components re-render on workspace/currency changes, so
   the exported formatters always reflect the active workspace.  Formatting
   only — there is no FX conversion in Phase 1.
   -------------------------------------------------------------------------- */
export interface ActiveCurrency {
  code: string;
  symbol: string;
}

let ACTIVE_CURRENCY: ActiveCurrency = { code: "GBP", symbol: "£" };
const listeners = new Set<() => void>();

export function getActiveCurrency(): ActiveCurrency {
  return ACTIVE_CURRENCY;
}

export function setActiveCurrency(code?: string | null, symbol?: string | null): void {
  const nextCode = (code || "GBP").toUpperCase();
  const nextSymbol = symbol || (nextCode === "GBP" ? "£" : nextCode === "USD" ? "$" : nextCode === "EUR" ? "€" : `${nextCode} `);
  if (ACTIVE_CURRENCY.code === nextCode && ACTIVE_CURRENCY.symbol === nextSymbol) return;
  ACTIVE_CURRENCY = { code: nextCode, symbol: nextSymbol };
  listeners.forEach((l) => l());
}

/** Subscribe to active-currency changes (used by hooks/tests). */
export function useActiveCurrency(): ActiveCurrency {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => ACTIVE_CURRENCY,
    () => ACTIVE_CURRENCY,
  );
}

function splitSign(v: number): [string, number] {
  if (Number.isNaN(v)) return ["", 0];
  return v < 0 ? ["−", Math.abs(v)] : ["", v];
}

export const num = (v: number, digits = 0): string =>
  new Intl.NumberFormat("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v);

/** Money amount in the active workspace currency, e.g. £1,234 or $1,234. */
export const money = (v: number, digits = 0): string => {
  const [sign, abs] = splitSign(v);
  return `${sign}${ACTIVE_CURRENCY.symbol}${num(abs, digits)}`;
};

/** Compact money for KPI cards / axis ticks, e.g. £1.23M, $12.4k. */
export const moneyCompact = (v: number): string => {
  const [sign, abs] = splitSign(v);
  const sym = ACTIVE_CURRENCY.symbol;
  if (abs >= 1_000_000) return `${sign}${sym}${(abs / 1_000_000).toFixed(2)}M`;
  if (abs >= 10_000) return `${sign}${sym}${(abs / 1_000).toFixed(1)}k`;
  if (abs >= 1_000) return `${sign}${sym}${(abs / 1_000).toFixed(2)}k`;
  return `${sign}${sym}${abs.toFixed(0)}`;
};

export const moneySigned = (v: number, digits = 0): string => `${v >= 0 ? "+" : "−"}${money(Math.abs(v), digits)}`;

/** Backwards-compatible names (now currency-aware). */
export const gbp = money;
export const gbpCompact = moneyCompact;
export const gbpSigned = moneySigned;

/** Axis tick without the trailing ".00" for whole values. */
export const axisMoney = (v: number): string => {
  if (Math.abs(v) >= 1_000_000) return moneyCompact(v);
  if (Math.abs(v) >= 1_000) return moneyCompact(v);
  return money(v, 0);
};

export const compact = (v: number): string => {
  const abs = Math.abs(v);
  if (abs >= 1_000_000) return `${(v / 1_000_000).toFixed(2)}M`;
  if (abs >= 10_000) return `${(v / 1_000).toFixed(1)}k`;
  return num(v);
};

export const pct = (v: number, digits = 1): string => `${v.toFixed(digits)}%`;

export const signedPct = (v: number, digits = 1): string => `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(digits)}%`;

export const monthLabel = (ym: string): string => {
  const [y, m] = ym.split("-").map(Number);
  const d = new Date(y, (m ?? 1) - 1, 1);
  return d.toLocaleDateString("en-GB", { month: "short", year: "2-digit" });
};

export const weekLabel = (iso: string): string => {
  const d = new Date(iso + "T00:00:00");
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
};

export const dateLabel = (iso: string): string => {
  const d = new Date(iso + "T00:00:00");
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
};

export const monthYearLabel = (iso?: string | null): string => {
  if (!iso) return "—";
  const d = new Date(iso.length <= 10 ? iso + "T00:00:00" : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", { month: "short", year: "numeric" });
};

export const titleCase = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);

/** Currencies supported by the backend config validator (code, symbol, name). */
export const CURRENCY_OPTIONS: { code: string; symbol: string; name: string }[] = [
  { code: "GBP", symbol: "£", name: "British Pound" },
  { code: "USD", symbol: "$", name: "US Dollar" },
  { code: "EUR", symbol: "€", name: "Euro" },
  { code: "AUD", symbol: "A$", name: "Australian Dollar" },
  { code: "CAD", symbol: "C$", name: "Canadian Dollar" },
  { code: "INR", symbol: "₹", name: "Indian Rupee" },
  { code: "SGD", symbol: "S$", name: "Singapore Dollar" },
  { code: "AED", symbol: "د.إ", name: "UAE Dirham" },
  { code: "ZAR", symbol: "R", name: "South African Rand" },
  { code: "JPY", symbol: "¥", name: "Japanese Yen" },
  { code: "CHF", symbol: "CHF ", name: "Swiss Franc" },
  { code: "SEK", symbol: "kr ", name: "Swedish Krona" },
  { code: "NZD", symbol: "NZ$", name: "New Zealand Dollar" },
  { code: "BRL", symbol: "R$", name: "Brazilian Real" },
  { code: "MXN", symbol: "MX$", name: "Mexican Peso" },
  { code: "PLN", symbol: "zł ", name: "Polish Zloty" },
  { code: "DKK", symbol: "kr ", name: "Danish Krone" },
  { code: "NOK", symbol: "kr ", name: "Norwegian Krone" },
];

/** "Next 12 months" / "Next 6 months" from a numeric outcome window. */
export const windowMonthsLabel = (m?: number | null): string => `${m ?? 12} months`;

// Palette aligned with the ACRU finance reference: lime/leaf green, chartreuse, amber-orange, charcoal, slate.
export const SEGMENT_COLORS: Record<string, string> = {
  Champions: "#6EBE28",
  "Loyal Customers": "#98D833",
  "New & Promising": "#525866",
  "At Risk": "#F59E3D",
  "Occasional / Regulars": "#ECE338",
  Hibernating: "#E87A3E",
};

export const segmentColor = (name: string): string => SEGMENT_COLORS[name] ?? "#9CA3AF";

export const CHART_COLORS = [
  "#6EBE28",
  "#98D833",
  "#F59E3D",
  "#ECE338",
  "#141517",
  "#525866",
  "#8AD12A",
  "#F39A38",
  "#9CA3AF",
  "#4B5563",
  "#D1D5DB",
];
