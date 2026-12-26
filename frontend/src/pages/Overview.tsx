import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  BadgePoundSterling,
  Boxes,
  Clock,
  Globe2,
  Repeat,
  ShoppingCart,
  Sparkles,
  Users,
} from "lucide-react";
import { useApi } from "../api";
import type { Overview } from "../types";
import {
  CHART_COLORS,
  compact,
  gbp,
  gbpCompact,
  monthLabel,
  num,
  pct,
  signedPct,
  weekLabel,
} from "../format";
import { Bar as MiniBar, ChartCard, ChartTooltip, ErrorBlock, LoadingBlock, StatCard } from "../components/ui";

export default function OverviewPage() {
  const { data, loading, error, reload } = useApi<Overview>("/api/overview");
  if (loading && !data) return <LoadingBlock />;
  if (error) return <ErrorBlock message={error} onRetry={reload} />;
  if (!data) return null;

  const { kpis, quality } = data;
  const monthly = data.monthly.map((m) => ({ ...m, label: monthLabel(m.month) }));
  const maxCountry = Math.max(...data.revenue_by_country.map((c) => c.revenue));
  const maxProduct = Math.max(...data.top_products.map((p) => p.revenue));
  const activeHours = data.revenue_by_hour.filter((h) => h.revenue > 0);
  const activeCategories = data.revenue_by_category;
  const top2Share = activeCategories.slice(0, 2).reduce((s, c) => s + c.share_pct, 0);
  const ukShare = data.revenue_by_country[0]?.share_pct ?? 0;
  const peakWeek = [...data.weekly_revenue].sort((a, b) => b.revenue - a.revenue)[0];
  const avgWeek = data.weekly_revenue.reduce((s, w) => s + w.revenue, 0) / data.weekly_revenue.length;
  const cleaningRows = [
    { label: "Raw rows (two sheets)", value: quality.rows_raw, tone: "neutral" },
    { label: "Exact duplicates removed", value: -quality.duplicates_removed, tone: "minus" },
    { label: "Cancellations / returns removed", value: -quality.cancelled_removed, tone: "minus" },
    { label: "Non-product lines removed", value: -quality.non_product_removed, tone: "minus" },
    { label: "Non-positive quantity / price", value: -(quality.nonpositive_qty_removed + quality.nonpositive_price_removed), tone: "minus" },
    { label: "Clean transaction lines", value: quality.rows_clean, tone: "plus" },
  ];

  return (
    <div className="page">
      <section className="kpi-grid">
        <StatCard
          label="Total revenue"
          value={gbpCompact(kpis.total_revenue)}
          icon={<BadgePoundSterling size={18} />}
          accent="teal"
          delta={`${signedPct(kpis.yoy_growth_pct)} YoY`}
          deltaTone={kpis.yoy_growth_pct >= 0 ? "up" : "down"}
          sub={kpis.yoy_window}
        />
        <StatCard
          label="Orders"
          value={num(kpis.total_orders)}
          icon={<ShoppingCart size={18} />}
          accent="indigo"
          sub={`${num(Math.round(kpis.total_units / 1_000_000 * 10) / 10, 1)}M units sold`}
        />
        <StatCard
          label="Identified customers"
          value={num(kpis.total_customers)}
          icon={<Users size={18} />}
          accent="sky"
          delta={`${pct(kpis.returning_customer_share_pct)} repeat`}
          deltaTone="flat"
          sub={`${gbp(kpis.avg_revenue_per_customer)} avg spend`}
        />
        <StatCard
          label="Average order value"
          value={gbp(kpis.avg_order_value, 2)}
          icon={<Repeat size={18} />}
          accent="amber"
          sub={`${num(kpis.total_products)} unique products`}
        />
        <StatCard
          label="Categories"
          value={String(activeCategories.length)}
          icon={<Boxes size={18} />}
          accent="violet"
          sub="Derived from product descriptions"
        />
        <StatCard
          label="Countries served"
          value={num(kpis.total_countries)}
          icon={<Globe2 size={18} />}
          accent="rose"
          sub={`UK ${pct(ukShare)} · ${pct(100 - ukShare)} export`}
        />
      </section>

      <section className="insight-strip">
        <div className="insight-chip">
          <Sparkles size={15} />
          <span>
            <strong>{pct(top2Share)}</strong> of revenue comes from {activeCategories[0]?.category} + {activeCategories[1]?.category}
          </span>
        </div>
        <div className="insight-chip">
          <span>
            Peak week <strong>{gbpCompact(peakWeek.revenue)}</strong> ({weekLabel(peakWeek.week)}) vs{" "}
            <strong>{gbpCompact(avgWeek)}</strong> average — holiday season drives the spike
          </span>
        </div>
        <div className="insight-chip">
          <span>
            Repeat customers account for <strong>{pct(kpis.returning_customer_share_pct)}</strong> of identified buyers
          </span>
        </div>
      </section>

      <section className="grid grid-2-1">
        <ChartCard
          title="Monthly revenue & orders"
          subtitle={`${monthLabel(monthly[0]?.month ?? "2009-12")} → ${monthLabel(monthly[monthly.length - 1]?.month ?? "2011-12")} · the business grows into a strong Nov–Dec peak each year`}
        >
          <ResponsiveContainer width="100%" height={300}>
            <ComposedChart data={monthly} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="revBar" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#2dd4bf" stopOpacity={0.95} />
                  <stop offset="100%" stopColor="#0d9488" stopOpacity={0.55} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="rgba(148,163,184,0.10)" vertical={false} />
              <XAxis dataKey="label" tick={{ fill: "#8494ad", fontSize: 11 }} axisLine={false} tickLine={false} interval={1} />
              <YAxis
                yAxisId="rev"
                tick={{ fill: "#8494ad", fontSize: 11 }}
                axisLine={false}
                tickLine={false}
                tickFormatter={(v) => `£${compact(v)}`}
                width={58}
              />
              <YAxis yAxisId="ord" orientation="right" tick={{ fill: "#8494ad", fontSize: 11 }} axisLine={false} tickLine={false} width={44} />
              <Tooltip
                content={
                  <ChartTooltip
                    formatter={(v: number, p: any) =>
                      p?.dataKey === "orders" || p?.name === "Orders" ? num(v) : gbp(v)
                    }
                  />
                }
                cursor={{ fill: "rgba(148,163,184,0.07)" }}
              />
              <Bar yAxisId="rev" dataKey="revenue" name="Revenue" fill="url(#revBar)" radius={[6, 6, 0, 0]} maxBarSize={30} />
              <Line yAxisId="ord" type="monotone" dataKey="orders" name="Orders" stroke="#818cf8" strokeWidth={2.2} dot={false} activeDot={{ r: 4 }} />
            </ComposedChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard title="Revenue by category" subtitle="11 categories derived from product description keywords">
          <div className="donut-layout">
            <div className="donut-wrap">
              <ResponsiveContainer width="100%" height={210}>
                <PieChart>
                  <Pie
                    data={activeCategories}
                    dataKey="revenue"
                    nameKey="category"
                    innerRadius={58}
                    outerRadius={92}
                    paddingAngle={2}
                    stroke="none"
                  >
                    {activeCategories.map((_, i) => (
                      <Cell key={i} fill={CHART_COLORS[i % CHART_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip content={<ChartTooltip formatter={(v: number) => gbp(v)} />} />
                </PieChart>
              </ResponsiveContainer>
              <div className="donut-center">
                <div className="donut-center-value">{gbpCompact(kpis.total_revenue)}</div>
                <div className="donut-center-label">Total</div>
              </div>
            </div>
            <ul className="legend-list">
              {activeCategories.map((c, i) => (
                <li key={c.category}>
                  <span className="legend-dot" style={{ background: CHART_COLORS[i % CHART_COLORS.length] }} />
                  <span className="legend-name">{c.category}</span>
                  <span className="legend-val">{pct(c.share_pct)}</span>
                </li>
              ))}
            </ul>
          </div>
        </ChartCard>
      </section>

      <section className="grid grid-2">
        <ChartCard title="Weekly revenue rhythm" subtitle={`${data.weekly_revenue.length} weeks · Dec 2009 – Nov 2011 · Nov–Dec peaks, post-Christmas closure weeks`} >
          <ResponsiveContainer width="100%" height={250}>
            <AreaChart data={data.weekly_revenue.map((w) => ({ ...w, label: weekLabel(w.week) }))} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="weeklyFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#2dd4bf" stopOpacity={0.38} />
                  <stop offset="100%" stopColor="#2dd4bf" stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="rgba(148,163,184,0.10)" vertical={false} />
              <XAxis dataKey="label" tick={{ fill: "#8494ad", fontSize: 11 }} axisLine={false} tickLine={false} interval={11} />
              <YAxis tick={{ fill: "#8494ad", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v) => `£${compact(v)}`} width={56} />
              <Tooltip content={<ChartTooltip formatter={(v: number) => gbp(v)} />} />
              <Area type="monotone" dataKey="revenue" name="Weekly revenue" stroke="#2dd4bf" strokeWidth={2} fill="url(#weeklyFill)" />
            </AreaChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard title="Revenue by country" subtitle={`Top 10 countries + Other · UK dominates with ${pct(ukShare)}`}>
          <div className="hbar-list">
            {data.revenue_by_country.map((c, i) => (
              <div className="hbar-row" key={c.country}>
                <span className="hbar-label">{c.country}</span>
                <div className="hbar-track">
                  <div
                    className="hbar-fill"
                    style={{
                      width: `${Math.max(1.5, (c.revenue / maxCountry) * 100)}%`,
                      background: i === 0 ? "linear-gradient(90deg,#2dd4bf,#38bdf8)" : "rgba(129,140,248,0.75)",
                    }}
                  />
                </div>
                <span className="hbar-val">{gbpCompact(c.revenue)}</span>
                <span className="hbar-pct">{pct(c.share_pct)}</span>
              </div>
            ))}
          </div>
        </ChartCard>
      </section>

      <section className="grid grid-1-2">
        <ChartCard title="Revenue by weekday" subtitle="Weekday order pattern (hours available for 2010–2011)">
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={data.revenue_by_weekday} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="rgba(148,163,184,0.10)" vertical={false} />
              <XAxis dataKey="day" tick={{ fill: "#8494ad", fontSize: 12 }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fill: "#8494ad", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v) => `£${compact(v)}`} width={56} />
              <Tooltip content={<ChartTooltip formatter={(v: number) => gbp(v)} />} cursor={{ fill: "rgba(148,163,184,0.07)" }} />
              <Bar dataKey="revenue" name="Revenue" radius={[6, 6, 0, 0]} maxBarSize={38}>
                {data.revenue_by_weekday.map((d, i) => (
                  <Cell key={i} fill={d.day === "Thu" || d.day === "Tue" ? "#f59e0b" : "rgba(245,158,11,0.55)"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard title="When do customers buy?" subtitle={`Revenue by hour of day · ${activeHours.length} active hours (08:00–20:00)`}>
          <ResponsiveContainer width="100%" height={220}>
            <AreaChart data={data.revenue_by_hour.map((h) => ({ ...h, label: `${String(h.hour).padStart(2, "0")}:00` }))} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="hourFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#818cf8" stopOpacity={0.45} />
                  <stop offset="100%" stopColor="#818cf8" stopOpacity={0.03} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="rgba(148,163,184,0.10)" vertical={false} />
              <XAxis dataKey="label" tick={{ fill: "#8494ad", fontSize: 10 }} axisLine={false} tickLine={false} interval={2} />
              <YAxis tick={{ fill: "#8494ad", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v) => `£${compact(v)}`} width={52} />
              <Tooltip content={<ChartTooltip formatter={(v: number) => gbp(v)} />} />
              <Area type="monotone" dataKey="revenue" name="Revenue" stroke="#818cf8" strokeWidth={2} fill="url(#hourFill)" />
            </AreaChart>
          </ResponsiveContainer>
        </ChartCard>
      </section>

      <section className="grid grid-2-1">
        <ChartCard title="Top products by revenue" subtitle="Product-level revenue across the full period">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Product</th>
                  <th>Category</th>
                  <th className="num">Units</th>
                  <th className="num">Revenue</th>
                  <th style={{ width: 110 }}>Share of #1</th>
                </tr>
              </thead>
              <tbody>
                {data.top_products.map((p, i) => (
                  <tr key={p.stock_code}>
                    <td className="muted">{i + 1}</td>
                    <td>
                      <div className="cell-strong">{p.name}</div>
                      <div className="cell-sub">{p.stock_code}</div>
                    </td>
                    <td>
                      <span className="tag">{p.category}</span>
                    </td>
                    <td className="num">{num(p.units)}</td>
                    <td className="num strong">{gbp(p.revenue)}</td>
                    <td>
                      <MiniBar value={(p.revenue / maxProduct) * 100} color="#2dd4bf" />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </ChartCard>

        <div className="stack">
          <ChartCard title="Data quality pipeline" subtitle="Every excluded row is accounted for">
            <ul className="funnel-list">
              {cleaningRows.map((r) => (
                <li key={r.label} className={`funnel-row ${r.tone}`}>
                  <span>{r.label}</span>
                  <strong>{r.value < 0 ? `−${num(Math.abs(r.value))}` : num(r.value)}</strong>
                </li>
              ))}
            </ul>
            <div className="quality-note">
              <Clock size={14} /> Rows without a customer ID ({num(quality.missing_customer_rows_clean)} clean lines,{" "}
              {pct(quality.missing_customer_revenue_share_pct)} of revenue) are kept for revenue analysis but excluded from
              customer-level models.
            </div>
          </ChartCard>
        </div>
      </section>
    </div>
  );
}
