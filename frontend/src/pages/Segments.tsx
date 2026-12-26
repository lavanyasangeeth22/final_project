import type { ReactNode } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { ArrowRight, Crown, Gem, HeartHandshake, MoonStar, Sprout, Users } from "lucide-react";
import { useApi } from "../api";
import type { Segments } from "../types";
import { gbp, gbpCompact, num, pct } from "../format";
import { ChartCard, ChartTooltip, ErrorBlock, InfoNote, LoadingBlock } from "../components/ui";

const SEGMENT_ICONS: Record<string, ReactNode> = {
  Champions: <Crown size={18} />,
  "Loyal Customers": <HeartHandshake size={18} />,
  "At Risk": <Gem size={18} />,
  "Occasional / Regulars": <Sprout size={18} />,
  Hibernating: <MoonStar size={18} />,
};

export default function SegmentsPage() {
  const { data, loading, error, reload } = useApi<Segments>("/api/segments");
  if (loading && !data) return <LoadingBlock label="Loading customer segments…" />;
  if (error) return <ErrorBlock message={error} onRetry={reload} />;
  if (!data) return null;

  const segments = [...data.segments].sort((a, b) => b.revenue - a.revenue);
  const totalCustomers = data.total_customers;
  const totalRevenue = segments.reduce((s, x) => s + x.revenue, 0);
  const chatty = segments.find((s) => s.name === "Champions");
  const atRisk = segments.find((s) => s.name === "At Risk");
  const chartSegs = ["Champions", "Loyal Customers", "New & Promising", "At Risk", "Occasional / Regulars", "Hibernating"];
  const segColor = (name: string) => segments.find((s) => s.name === name)?.color ?? "#94a3b8";
  const chartTicksX = [1, 2, 5, 10, 25, 50, 100, 200];

  return (
    <div className="page">
      <section className="kpi-grid kpi-grid-4">
        <div className="stat-card accent-teal">
          <div className="stat-card-top">
            <span className="stat-card-label">Customers segmented</span>
            <span className="stat-card-icon"><Users size={18} /></span>
          </div>
          <div className="stat-card-value">{num(totalCustomers)}</div>
          <div className="stat-card-bottom"><span className="stat-card-sub">All identified customers, snapshot {data.snapshot_date}</span></div>
        </div>
        <div className="stat-card accent-amber">
          <div className="stat-card-top">
            <span className="stat-card-label">Champions</span>
            <span className="stat-card-icon"><Crown size={18} /></span>
          </div>
          <div className="stat-card-value">{chatty ? pct(chatty.revenue_share_pct) : "—"}</div>
          <div className="stat-card-bottom">
            <span className="stat-card-sub">{chatty ? `${num(chatty.customers)} customers (${pct(chatty.share_pct)}) generate ${gbpCompact(chatty.revenue)}` : ""}</span>
          </div>
        </div>
        <div className="stat-card accent-rose">
          <div className="stat-card-top">
            <span className="stat-card-label">At Risk — value to protect</span>
            <span className="stat-card-icon"><Gem size={18} /></span>
          </div>
          <div className="stat-card-value">{atRisk ? gbpCompact(atRisk.revenue) : "—"}</div>
          <div className="stat-card-bottom">
            <span className="stat-card-sub">{atRisk ? `${num(atRisk.customers)} customers · avg ${num(atRisk.avg_recency_days, 0)} days since last order` : ""}</span>
          </div>
        </div>
        <div className="stat-card accent-indigo">
          <div className="stat-card-top">
            <span className="stat-card-label">Clustering quality</span>
            <span className="stat-card-icon"><Sprout size={18} /></span>
          </div>
          <div className="stat-card-value">k = {data.k}</div>
          <div className="stat-card-bottom"><span className="stat-card-sub">Silhouette {data.silhouette.toFixed(3)} · chosen for actionable granularity</span></div>
        </div>
      </section>

      <section className="segment-grid">
        {segments.map((s) => (
          <article className="segment-card" key={s.name} style={{ ["--seg" as any]: s.color }}>
            <div className="segment-card-head">
              <span className="segment-icon" style={{ background: `${s.color}22`, color: s.color }}>
                {SEGMENT_ICONS[s.name] ?? <Users size={18} />}
              </span>
              <div>
                <h3 style={{ color: s.color }}>{s.name}</h3>
                <p className="segment-desc">{s.description}</p>
              </div>
            </div>
            <div className="segment-metrics">
              <div>
                <span className="metric-label">Customers</span>
                <strong>{num(s.customers)}</strong>
                <span className="metric-sub">{pct(s.share_pct)} of base</span>
              </div>
              <div>
                <span className="metric-label">Revenue</span>
                <strong>{gbpCompact(s.revenue)}</strong>
                <span className="metric-sub">{pct(s.revenue_share_pct)} of total</span>
              </div>
              <div>
                <span className="metric-label">Avg spend</span>
                <strong>{gbp(s.avg_monetary)}</strong>
                <span className="metric-sub">{num(s.avg_frequency, 1)} orders / avg</span>
              </div>
              <div>
                <span className="metric-label">Avg recency</span>
                <strong>{num(s.avg_recency_days, 0)}d</strong>
                <span className="metric-sub">AOV {gbp(s.avg_order_value, 0)}</span>
              </div>
            </div>
            <div className="segment-rfm">
              {[
                ["R", s.r_score],
                ["F", s.f_score],
                ["M", s.m_score],
              ].map(([k, v]) => (
                <div className="rfm-pill" key={k as string}>
                  <span>{k}</span>
                  <strong>{(v as number).toFixed(1)}</strong>
                </div>
              ))}
              <span className="rfm-hint">avg quintile score (5 = best)</span>
            </div>
            <div className="segment-action" style={{ borderColor: `${s.color}44` }}>
              <ArrowRight size={14} />
              <span>{s.action}</span>
            </div>
          </article>
        ))}
      </section>

      <section className="grid grid-1-2">
        <ChartCard title="Customer mix" subtitle="Share of identified customers by segment">
          <div className="donut-layout">
            <div className="donut-wrap">
              <ResponsiveContainer width="100%" height={220}>
                <PieChart>
                  <Pie data={segments} dataKey="customers" nameKey="name" innerRadius={60} outerRadius={95} paddingAngle={2} stroke="none">
                    {segments.map((s) => (
                      <Cell key={s.name} fill={s.color} />
                    ))}
                  </Pie>
                  <Tooltip content={<ChartTooltip formatter={(v: number) => `${num(v)} customers`} />} />
                </PieChart>
              </ResponsiveContainer>
              <div className="donut-center">
                <div className="donut-center-value">{num(totalCustomers)}</div>
                <div className="donut-center-label">customers</div>
              </div>
            </div>
            <ul className="legend-list">
              {segments.map((s) => (
                <li key={s.name}>
                  <span className="legend-dot" style={{ background: s.color }} />
                  <span className="legend-name">{s.name}</span>
                  <span className="legend-val">{pct(s.share_pct)}</span>
                </li>
              ))}
            </ul>
          </div>
        </ChartCard>

        <ChartCard title="Revenue concentration" subtitle="Champions are a minority of customers but the majority of revenue">
          <div className="rev-share-list">
            {segments.map((s) => (
              <div className="rev-share-row" key={s.name}>
                <div className="rev-share-head">
                  <span className="rev-share-name">
                    <i className="seg-dot" style={{ background: s.color }} /> {s.name}
                  </span>
                  <span className="rev-share-val">
                    <strong>{gbpCompact(s.revenue)}</strong> · {pct(s.revenue_share_pct)}
                  </span>
                </div>
                <div className="hbar-track">
                  <div
                    className="hbar-fill"
                    style={{
                      width: `${Math.max(2, (s.revenue / totalRevenue) * 100)}%`,
                      background: `linear-gradient(90deg, ${s.color}, ${s.color}aa)`,
                    }}
                  />
                </div>
                <div className="rev-share-meta">
                  {pct(s.share_pct)} of customers → {pct(s.revenue_share_pct)} of revenue
                </div>
              </div>
            ))}
          </div>
        </ChartCard>
      </section>

      <ChartCard
        title="RFM landscape — frequency, recency and spend"
        subtitle="Each bubble is a customer (random sample of 900). X = order frequency (log scale), Y = days since last order, bubble size = monetary value"
        footer={
          <div className="legend-inline">
            {chartSegs.map((name) => (
              <span key={name}>
                <i className="swatch dot" style={{ background: segColor(name) }} /> {name}
              </span>
            ))}
          </div>
        }
      >
        <ResponsiveContainer width="100%" height={380}>
          <ScatterChart margin={{ top: 12, right: 18, left: 0, bottom: 8 }}>
            <CartesianGrid stroke="rgba(148,163,184,0.10)" />
            <XAxis
              type="number"
              dataKey="frequency"
              name="Orders"
              scale="log"
              domain={[1, 200]}
              ticks={chartTicksX}
              tickFormatter={(v) => `${v}`}
              tick={{ fill: "#8494ad", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              label={{ value: "Order frequency (log scale)", position: "insideBottom", offset: -2, fill: "#64748b", fontSize: 11 }}
            />
            <YAxis
              type="number"
              dataKey="recency_days"
              name="Days since last order"
              domain={[0, 800]}
              tick={{ fill: "#8494ad", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              width={44}
              label={{ value: "Recency (days)", angle: -90, position: "insideLeft", fill: "#64748b", fontSize: 11 }}
            />
            <ZAxis type="number" dataKey="monetary" range={[24, 420]} name="Monetary value" />
            <Tooltip
              cursor={{ strokeDasharray: "4 4", stroke: "rgba(148,163,184,0.4)" }}
              content={({ active, payload }: any) => {
                if (!active || !payload || !payload.length) return null;
                const p = payload[0].payload;
                return (
                  <div className="chart-tip">
                    <div className="chart-tip-title">{p.segment}</div>
                    <div className="chart-tip-row"><span className="chart-tip-name">Orders</span><span className="chart-tip-val">{p.frequency}</span></div>
                    <div className="chart-tip-row"><span className="chart-tip-name">Days since last order</span><span className="chart-tip-val">{p.recency_days}</span></div>
                    <div className="chart-tip-row"><span className="chart-tip-name">Total spend</span><span className="chart-tip-val">{gbp(p.monetary)}</span></div>
                    <div className="chart-tip-row"><span className="chart-tip-name">RFM scores</span><span className="chart-tip-val">{p.r} / {p.f} / {p.m}</span></div>
                  </div>
                );
              }}
            />
            {chartSegs.map((name) => {
              const pts = data.points.filter((p) => p.segment === name);
              if (pts.length === 0) return null;
              return (
                <Scatter
                  key={name}
                  name={name}
                  data={pts}
                  fill={segColor(name)}
                  fillOpacity={0.55}
                  stroke={segColor(name)}
                  strokeOpacity={0.7}
                />
              );
            })}
          </ScatterChart>
        </ResponsiveContainer>
      </ChartCard>

      <section className="grid grid-2-1">
        <ChartCard title="Segment profile table" subtitle="Averages across all customers in each cluster">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Segment</th>
                  <th className="num">Customers</th>
                  <th className="num">Revenue</th>
                  <th className="num">Rev share</th>
                  <th className="num">Recency</th>
                  <th className="num">Orders</th>
                  <th className="num">Avg spend</th>
                  <th className="num">AOV</th>
                  <th className="num">R / F / M</th>
                </tr>
              </thead>
              <tbody>
                {segments.map((s) => (
                  <tr key={s.name}>
                    <td className="strong">
                      <span className="seg-dot" style={{ background: s.color }} /> {s.name}
                    </td>
                    <td className="num">{num(s.customers)} <span className="muted">({pct(s.share_pct, 0)})</span></td>
                    <td className="num">{gbpCompact(s.revenue)}</td>
                    <td className="num strong">{pct(s.revenue_share_pct)}</td>
                    <td className="num">{num(s.avg_recency_days, 0)}d</td>
                    <td className="num">{num(s.avg_frequency, 1)}</td>
                    <td className="num">{gbp(s.avg_monetary)}</td>
                    <td className="num">{gbp(s.avg_order_value, 0)}</td>
                    <td className="num muted">{s.r_score.toFixed(1)} / {s.f_score.toFixed(1)} / {s.m_score.toFixed(1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </ChartCard>

        <div className="stack">
          <ChartCard title="Choosing k" subtitle="Silhouette score by number of clusters">
            <ResponsiveContainer width="100%" height={172}>
              <BarChart data={data.silhouette_by_k} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                <CartesianGrid stroke="rgba(148,163,184,0.10)" vertical={false} />
                <XAxis dataKey="k" tick={{ fill: "#8494ad", fontSize: 12 }} axisLine={false} tickLine={false} tickFormatter={(v) => `k=${v}`} />
                <YAxis domain={[0.25, 0.45]} tick={{ fill: "#8494ad", fontSize: 11 }} axisLine={false} tickLine={false} />
                <Tooltip content={<ChartTooltip formatter={(v: number) => v.toFixed(3)} />} cursor={{ fill: "rgba(148,163,184,0.07)" }} />
                <Bar dataKey="silhouette" name="Silhouette" radius={[6, 6, 0, 0]} maxBarSize={42}>
                  {data.silhouette_by_k.map((d) => (
                    <Cell key={d.k} fill={d.k === data.k ? "#2dd4bf" : "rgba(129,140,248,0.55)"} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
            <p className="fine-print">
              k=3 has the highest silhouette ({data.silhouette_by_k.find((d) => d.k === 3)?.silhouette.toFixed(3)}), but we choose the
              largest k within 0.05 of the best — <strong>k={data.k}</strong> ({data.silhouette.toFixed(3)}) — because five segments give
              marketing teams distinct, actionable groups without sacrificing much cohesion.
            </p>
          </ChartCard>

          <div className="card method-card">
            <h3 className="card-title">Method</h3>
            <ul className="bullet-list">
              <li><strong>Features:</strong> {data.features.join(", ")}</li>
              <li><strong>Algorithm:</strong> K-Means (n_init=10, seed 42) on standardized features; k chosen by silhouette across k = 3–7.</li>
              <li><strong>RFM scores:</strong> quintiles 1–5 (5 = best) computed on recency, frequency and monetary value.</li>
              <li><strong>Labels:</strong> clusters are named by their RFM profile — most valuable cluster first, then at-risk, new, loyal, occasional, hibernating.</li>
            </ul>
            <InfoNote>
              Segments describe <strong>observed purchase behaviour</strong> over Dec 2009 – Dec 2011. They are descriptive, not causal —
              use them to prioritise campaigns, then validate with controlled tests.
            </InfoNote>
          </div>
        </div>
      </section>
    </div>
  );
}
