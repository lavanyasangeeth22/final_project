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

// Palette lifted from the reference design: indigo, teal, amber, ink, slate.
export const SEGMENT_COLORS: Record<string, string> = {
  Champions: "#4734F6",
  "Loyal Customers": "#3B9181",
  "New & Promising": "#8B5CF6",
  "At Risk": "#F8AF1C",
  "Occasional / Regulars": "#3B82F6",
  Hibernating: "#F43F5E",
};

export const segmentColor = (name: string): string => SEGMENT_COLORS[name] ?? "#B4BDCA";

export const CHART_COLORS = [
  "#4734F6",
  "#3B9181",
  "#F8AF1C",
  "#3B82F6",
  "#8B5CF6",
  "#F43F5E",
  "#0EA5E9",
  "#F97316",
  "#EC4899",
  "#2FB574",
  "#B4BDCA",
];
