export const gbp = (v: number, digits = 0): string =>
  new Intl.NumberFormat("en-GB", {
    style: "currency",
    currency: "GBP",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(v);

export const gbpCompact = (v: number): string => {
  const abs = Math.abs(v);
  if (abs >= 1_000_000) return `£${(v / 1_000_000).toFixed(2)}M`;
  if (abs >= 10_000) return `£${(v / 1_000).toFixed(1)}k`;
  if (abs >= 1_000) return `£${(v / 1_000).toFixed(2)}k`;
  return `£${v.toFixed(0)}`;
};

export const gbpSigned = (v: number, digits = 0): string => `${v >= 0 ? "+" : "−"}${gbp(Math.abs(v), digits)}`;

export const num = (v: number, digits = 0): string =>
  new Intl.NumberFormat("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v);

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

export const titleCase = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);

export const SEGMENT_COLORS: Record<string, string> = {
  Champions: "#14b8a6",
  "Loyal Customers": "#38bdf8",
  "New & Promising": "#a78bfa",
  "At Risk": "#f59e0b",
  "Occasional / Regulars": "#818cf8",
  Hibernating: "#f43f5e",
};

export const segmentColor = (name: string): string => SEGMENT_COLORS[name] ?? "#94a3b8";

export const CHART_COLORS = [
  "#2dd4bf",
  "#818cf8",
  "#38bdf8",
  "#f59e0b",
  "#fb7185",
  "#a78bfa",
  "#34d399",
  "#fb923c",
  "#22d3ee",
  "#f472b6",
  "#94a3b8",
];
