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
import { Boxes, Clock, Globe2, Repeat, ShoppingCart, Sparkles, Users, Wallet } from "lucide-react";
import { useApi } from "../api";
import { useWorkspace } from "../workspace";
import type { Overview } from "../types";
import {
  CHART_COLORS,
  axisMoney,
  gbp,
  gbpCompact,
  monthLabel,
  money,
  moneyCompact,
  num,
  pct,
  signedPct,
  weekLabel,
} from "../format";
import { Bar as MiniBar, ChartCard, ChartTooltip, EmptyBlock, ErrorBlock, LoadingBlock, StatCard } from "../components/ui";

export default function OverviewPage() {
  const ws = useWorkspace();
  const { data, loading, error, reload } = useApi<Overview>("/api/overview");
  if (loading && !data) return <LoadingBlock />;
  if (error) return <ErrorBlock message={typeof error === "string" ? error : error.detail} onRetry={reload} />;
  if (!data) return null;

  const { kpis } = data;
  const quality = data.quality ?? ({} as Overview["quality"]);
  const q = (v: number | undefined | null) => v ?? 0;

  const monthly = (data.monthly ?? []).map((m) => ({ ...m, label: monthLabel(m.month) }));
  const weekly = data.weekly_revenue ?? [];
  const categories = data.revenue_by_category ?? [];
  const countries = data.revenue_by_country ?? [];
  const weekday = data.revenue_by_weekday ?? [];
  const hours = data.revenue_by_hour ?? [];
  const products = data.top_products ?? [];

  const maxCountry = Math.max(1, ...countries.map((c) => c.revenue));
  const maxProduct = Math.max(1, ...products.map((p) => p.revenue));
  const activeHours = hours.filter((h) => h.revenue > 0);
  const top2Share = categories.slice(0, 2).reduce((s, c) => s + c.share_pct, 0);
  const topCountry = countries[0];
  const peakWeek = [...weekly].sort((a, b) => b.revenue - a.revenue)[0];
  const avgWeek = weekly.length ? weekly.reduce((s, w) => s + w.revenue, 0) / weekly.length : 0;
  const firstMonth = monthly[0]?.month;
  const lastMonth = monthly[monthly.length - 1]?.month;
  const weekRange =
    weekly.length > 0 ? `${weekLabel(weekly[0].week)} ${weekly[0].week.slice(0, 4)} – ${weekLabel(weekly[weekly.length - 1].week)} ${weekly[weekly.length - 1].week.slice(0, 4)}` : "";

  const cleaningRows = [
    { label: "Raw rows", value: q(quality.rows_raw), tone: "neutral" },
    { label: "Exact duplicates removed", value: -q(quality.duplicates_removed), tone: "minus" },
    { label: "Returns / cancellations removed", value: -q(quality.cancelled_removed), tone: "minus" },
    { label: "Invalid dates removed", value: -q(quality.invalid_date_removed), tone: "minus" },
    { label: "Non-product lines removed", value: -q(quality.non_product_removed), tone: "minus" },
    { label: "Non-positive quantity / price", value: -(q(quality.nonpositive_qty_removed) + q(quality.nonpositive_price_removed)), tone: "minus" },
    { label: "Clean transaction lines", value: q(quality.rows_clean), tone: "plus" },
  ].filter((r) => r.tone !== "minus" || r.value !== 0);

  const catMode = ws.detail?.categories_mode;
  const catSub =
    catMode === "mapped"
      ? "From your mapped category column"
      : catMode === "classifier"
        ? `${categories.length} categories derived from product names`
        : `${categories.length} categor${categories.length === 1 ? "y" : "ies"} in this dataset`;

  return (
    <div className="page">
      <section className="kpi-grid">
        <StatCard
          label="Total revenue"
          value={moneyCompact(kpis.total_revenue)}
          icon={<Wallet size={18} />}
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
          sub={`${num(kpis.total_units)} units sold`}
        />
        <StatCard
          label="Identified customers"
          value={num(kpis.total_customers)}
          icon={<Users size={18} />}
          accent="sky"
          delta={`${pct(kpis.returning_customer_share_pct)} repeat`}
          deltaTone="flat"
          sub={`${money(kpis.avg_revenue_per_customer)} avg spend`}
        />
        <StatCard
          label="Average order value"
          value={money(kpis.avg_order_value, 2)}
          icon={<Repeat size={18} />}
          accent="amber"
          sub={`${num(kpis.total_products)} unique products`}
        />
        <StatCard
          label="Categories"
          value={String(categories.length)}
          icon={<Boxes size={18} />}
          accent="violet"
          sub={catMode === "mapped" ? "From mapped category column" : "Assigned during data preparation"}
        />
        <StatCard
          label="Countries served"
          value={num(kpis.total_countries)}
          icon={<Globe2 size={18} />}
          accent="rose"
          sub={
            topCountry
              ? countries.length > 1
                ? `${topCountry.country} ${pct(topCountry.share_pct)} · ${pct(100 - topCountry.share_pct)} other`
                : `${topCountry.country} · all revenue`
              : "No country column mapped"
          }
        />
      </section>

      <section className="insight-strip">
        {categories.length > 0 && (
          <div className="insight-chip">
            <Sparkles size={15} />
            <span>
              {categories.length > 1 ? (
                <>
                  <strong>{pct(top2Share)}</strong> of revenue comes from {categories[0]?.category} + {categories[1]?.category}
                </>
              ) : (
                <>
                  <strong>{pct(categories[0]?.share_pct ?? 0)}</strong> of revenue comes from {categories[0]?.category}
                </>
              )}
            </span>
          </div>
        )}
        {peakWeek && (
          <div className="insight-chip">
            <span>
              Peak week <strong>{moneyCompact(peakWeek.revenue)}</strong> ({weekLabel(peakWeek.week)}) vs{" "}
              <strong>{moneyCompact(avgWeek)}</strong> average week
            </span>
          </div>
        )}
        <div className="insight-chip">
          <span>
            Repeat customers account for <strong>{pct(kpis.returning_customer_share_pct)}</strong> of identified buyers
          </span>
        </div>
      </section>

      <section className="grid grid-2-1">
        <ChartCard
          title="Monthly revenue & orders"
          subtitle={
            firstMonth && lastMonth
              ? `${monthLabel(firstMonth)} → ${monthLabel(lastMonth)} · ${monthly.length} months`
              : "Monthly revenue and orders"
          }
        >
          {monthly.length === 0 ? (
            <EmptyBlock message="No monthly history is available for this dataset." />
          ) : (
            <ResponsiveContainer width="100%" height={300}>
              <ComposedChart data={monthly} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="revBar" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#3B9181" stopOpacity={0.95} />
                    <stop offset="100%" stopColor="#2C7265" stopOpacity={0.55} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
                <XAxis dataKey="label" tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} interval="preserveStartEnd" />
                <YAxis
                  yAxisId="rev"
                  tick={{ fill: "#8A90A0", fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  tickFormatter={axisMoney}
                  width={64}
                />
                <YAxis yAxisId="ord" orientation="right" tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} width={44} />
                <Tooltip
                  content={
                    <ChartTooltip
                      formatter={(v: number, p: any) =>
                        p?.dataKey === "orders" || p?.name === "Orders" ? num(v) : gbp(v)
                      }
                    />
                  }
                  cursor={{ fill: "rgba(71,52,246,0.05)" }}
                />
                <Bar yAxisId="rev" dataKey="revenue" name="Revenue" fill="url(#revBar)" radius={[6, 6, 0, 0]} maxBarSize={30} />
                <Line yAxisId="ord" type="monotone" dataKey="orders" name="Orders" stroke="#4734F6" strokeWidth={2.2} dot={false} activeDot={{ r: 4 }} />
              </ComposedChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard title="Revenue by category" subtitle={catSub}>
          {categories.length === 0 ? (
            <EmptyBlock message="No category breakdown is available for this dataset." />
          ) : (
            <div className="donut-layout">
              <div className="donut-wrap">
                <ResponsiveContainer width="100%" height={210}>
                  <PieChart>
                    <Pie
                      data={categories}
                      dataKey="revenue"
                      nameKey="category"
                      innerRadius={58}
                      outerRadius={92}
                      paddingAngle={2}
                      stroke="none"
                    >
                      {categories.map((_, i) => (
                        <Cell key={i} fill={CHART_COLORS[i % CHART_COLORS.length]} />
                      ))}
                    </Pie>
                    <Tooltip content={<ChartTooltip formatter={(v: number) => gbp(v)} />} />
                  </PieChart>
                </ResponsiveContainer>
                <div className="donut-center">
                  <div className="donut-center-value">{moneyCompact(kpis.total_revenue)}</div>
                  <div className="donut-center-label">Total</div>
                </div>
              </div>
              <ul className="legend-list">
                {categories.map((c, i) => (
                  <li key={c.category}>
                    <span className="legend-dot" style={{ background: CHART_COLORS[i % CHART_COLORS.length] }} />
                    <span className="legend-name">{c.category}</span>
                    <span className="legend-val">{pct(c.share_pct)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </ChartCard>
      </section>

      <section className="grid grid-2">
        <ChartCard
          title="Weekly revenue rhythm"
          subtitle={weekly.length ? `${weekly.length} weeks · ${weekRange}` : "Weekly revenue"}
        >
          {weekly.length === 0 ? (
            <EmptyBlock message="No weekly history is available for this dataset." />
          ) : (
            <ResponsiveContainer width="100%" height={250}>
              <AreaChart data={weekly.map((w) => ({ ...w, label: weekLabel(w.week) }))} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="weeklyFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#3B9181" stopOpacity={0.38} />
                    <stop offset="100%" stopColor="#3B9181" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
                <XAxis
                  dataKey="label"
                  tick={{ fill: "#8A90A0", fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  interval={Math.max(0, Math.ceil(weekly.length / 6) - 1)}
                />
                <YAxis tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={axisMoney} width={62} />
                <Tooltip content={<ChartTooltip formatter={(v: number) => gbp(v)} />} />
                <Area type="monotone" dataKey="revenue" name="Weekly revenue" stroke="#3B9181" strokeWidth={2} fill="url(#weeklyFill)" />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard
          title="Revenue by country"
          subtitle={
            countries.length === 0
              ? "Needs a mapped country column"
              : countries.length > 1
                ? `Top ${Math.min(10, countries.length)} countries${countries.length > 10 ? " + Other" : ""} · ${topCountry?.country} leads with ${pct(topCountry?.share_pct ?? 0)}`
                : `${countries[0]?.country} · all revenue`
          }
        >
          {countries.length === 0 ? (
            <EmptyBlock message="Upload data with a country column to see the geographic split." />
          ) : (
            <div className="hbar-list">
              {countries.map((c, i) => (
                <div className="hbar-row" key={c.country}>
                  <span className="hbar-label">{c.country}</span>
                  <div className="hbar-track">
                    <div
                      className="hbar-fill"
                      style={{
                        width: `${Math.max(1.5, (c.revenue / maxCountry) * 100)}%`,
                        background: i === 0 ? "linear-gradient(90deg,#3B9181,#3B82F6)" : "rgba(71,52,246,0.75)",
                      }}
                    />
                  </div>
                  <span className="hbar-val">{moneyCompact(c.revenue)}</span>
                  <span className="hbar-pct">{pct(c.share_pct)}</span>
                </div>
              ))}
            </div>
          )}
        </ChartCard>
      </section>

      <section className="grid grid-1-2">
        <ChartCard title="Revenue by weekday" subtitle="Which days of the week bring in the most revenue">
          {weekday.length === 0 ? (
            <EmptyBlock message="No weekday breakdown is available." />
          ) : (
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={weekday} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
                <XAxis dataKey="day" tick={{ fill: "#8A90A0", fontSize: 12 }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={axisMoney} width={62} />
                <Tooltip content={<ChartTooltip formatter={(v: number) => gbp(v)} />} cursor={{ fill: "rgba(71,52,246,0.05)" }} />
                <Bar dataKey="revenue" name="Revenue" radius={[6, 6, 0, 0]} maxBarSize={38}>
                  {weekday.map((d, i) => {
                    const top = d.revenue === Math.max(...weekday.map((x) => x.revenue));
                    return <Cell key={i} fill={top ? "#F8AF1C" : "rgba(248,175,28,0.55)"} />;
                  })}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard
          title="When do customers buy?"
          subtitle={
            activeHours.length > 0
              ? `Revenue by hour of day · ${activeHours.length} active hours`
              : "Revenue by hour of day"
          }
        >
          {activeHours.length === 0 ? (
            <EmptyBlock message="Hour-of-day data isn't available for this upload — order timestamps weren't part of the mapped columns." />
          ) : (
            <ResponsiveContainer width="100%" height={220}>
              <AreaChart data={hours.map((h) => ({ ...h, label: `${String(h.hour).padStart(2, "0")}:00` }))} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="hourFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#4734F6" stopOpacity={0.45} />
                    <stop offset="100%" stopColor="#4734F6" stopOpacity={0.03} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
                <XAxis dataKey="label" tick={{ fill: "#8A90A0", fontSize: 10 }} axisLine={false} tickLine={false} interval={2} />
                <YAxis tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={axisMoney} width={62} />
                <Tooltip content={<ChartTooltip formatter={(v: number) => gbp(v)} />} />
                <Area type="monotone" dataKey="revenue" name="Revenue" stroke="#4734F6" strokeWidth={2} fill="url(#hourFill)" />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </ChartCard>
      </section>

      <section className="grid grid-2-1">
        <ChartCard title="Top products by revenue" subtitle="Product-level revenue across the full period">
          {products.length === 0 ? (
            <EmptyBlock message="No product rows are available for this dataset." />
          ) : (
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
                  {products.map((p, i) => (
                    <tr key={`${p.stock_code ?? p.name}-${i}`}>
                      <td className="muted">{i + 1}</td>
                      <td>
                        <div className="cell-strong">{p.name}</div>
                        {p.stock_code && <div className="cell-sub">{p.stock_code}</div>}
                      </td>
                      <td>
                        <span className="tag">{p.category}</span>
                      </td>
                      <td className="num">{num(p.units)}</td>
                      <td className="num strong">{money(p.revenue)}</td>
                      <td>
                        <MiniBar value={(p.revenue / maxProduct) * 100} color="#3B9181" />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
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
              <Clock size={14} /> Rows without a customer ID ({num(q(quality.missing_customer_rows_clean))} clean lines,{" "}
              {pct(q(quality.missing_customer_revenue_share_pct))} of revenue) are kept for revenue analysis but excluded from
              customer-level models.
            </div>
          </ChartCard>
        </div>
      </section>
    </div>
  );
}
