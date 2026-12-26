import { useEffect, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ArrowRight,
  BadgePoundSterling,
  ChevronLeft,
  ChevronRight,
  Crosshair,
  Flame,
  Search,
  ShieldAlert,
  Target,
  X,
} from "lucide-react";
import { useApi } from "../api";
import type { ChurnClv, CustomerFilters, CustomerList, CustomerRow } from "../types";
import { gbp, gbpCompact, num, pct } from "../format";
import {
  Bar as MiniBar,
  ChartCard,
  ChartTooltip,
  EmptyBlock,
  ErrorBlock,
  InfoNote,
  LoadingBlock,
  Pill,
  StatCard,
} from "../components/ui";

const BAND_META: Record<string, { color: string; tone: string; desc: string }> = {
  Low: { color: "#2FB574", tone: "good", desc: "churn prob < 25%" },
  Medium: { color: "#3B82F6", tone: "info", desc: "25% – 50%" },
  High: { color: "#F8AF1C", tone: "warn", desc: "50% – 75%" },
  Critical: { color: "#F43F5E", tone: "bad", desc: "≥ 75%" },
};

function riskTone(p: number): "good" | "info" | "warn" | "bad" {
  if (p >= 0.75) return "bad";
  if (p >= 0.5) return "warn";
  if (p >= 0.25) return "info";
  return "good";
}

function riskLabel(p: number): string {
  if (p >= 0.75) return "Critical";
  if (p >= 0.5) return "High";
  if (p >= 0.25) return "Medium";
  return "Low";
}

const shortModel = (name: string) => name.replace(" (baseline)", "");

export default function ChurnClvPage() {
  const { data, loading, error, reload } = useApi<ChurnClv>("/api/churn-clv");
  if (loading && !data) return <LoadingBlock label="Loading churn & CLV artefacts…" />;
  if (error) return <ErrorBlock message={error} onRetry={reload} />;
  if (!data) return null;

  const churn = data.churn;
  const clv = data.clv;
  const bestClf = churn.comparison[churn.best_model];
  const bestClv = clv.comparison[clv.best_model];

  const churnRows = Object.entries(churn.comparison).map(([name, m]) => ({ name: shortModel(name), ...m, isBest: name === churn.best_model }));
  const clvRows = Object.entries(clv.comparison).map(([name, m]) => ({ name, ...m, isBest: name === clv.best_model }));
  const maxClvMae = Math.max(...clvRows.map((r) => r.mae));

  const calibrationRows = churn.calibration.map((c) => ({
    ...c,
    label: `Q${c.bin}`,
    predicted_pct: Math.round(c.mean_predicted * 1000) / 10,
    actual_pct: Math.round(c.actual_churn_rate * 1000) / 10,
  }));

  const segClv = [...clv.segment_clv];
  const segPalette: Record<string, string> = {
    Champions: "#3B9181",
    "Loyal Customers": "#3B82F6",
    "New & Promising": "#8B5CF6",
    "At Risk": "#F8AF1C",
    "Occasional / Regulars": "#4734F6",
    Hibernating: "#F43F5E",
  };

  return (
    <div className="page">
      <section className="kpi-grid kpi-grid-4">
        <StatCard
          label={`Churn model ROC-AUC · ${shortModel(churn.best_model)}`}
          value={bestClf.roc_auc.toFixed(3)}
          icon={<ShieldAlert size={18} />}
          accent="rose"
          delta={`PR-AUC ${bestClf.pr_auc.toFixed(3)}`}
          deltaTone="flat"
          sub={`Brier ${bestClf.brier.toFixed(3)} · recall@top-20% ${pct(bestClf.recall_top20pct * 100, 1)}`}
        />
        <StatCard
          label={`CLV model MAE · ${clv.best_model.replace("Two-part ratio ", "")}`}
          value={gbp(bestClv.mae)}
          icon={<BadgePoundSterling size={18} />}
          accent="teal"
          delta={`R² ${bestClv.r2?.toFixed(3)}`}
          deltaTone="flat"
          sub={`vs ${gbp(clv.comparison["Historic spend baseline"].mae)} historic-spend baseline`}
        />
        <StatCard
          label="Predicted 12-month CLV (portfolio)"
          value={gbpCompact(clv.total_predicted_clv)}
          icon={<Target size={18} />}
          accent="indigo"
          sub={`Across ${num(segClv.reduce((s, x) => s + x.customers, 0))} scored customers`}
        />
        <StatCard
          label="Average predicted CLV"
          value={gbp(clv.avg_predicted_clv)}
          icon={<Crosshair size={18} />}
          accent="amber"
          sub={`Holdout churn rate ${pct(data.modeling_setup.churn_rate_test * 100, 1)} (12 months)`}
        />
      </section>

      <section className="risk-grid">
        {churn.risk_bands.map((b) => {
          const meta = BAND_META[b.band];
          return (
            <div className="risk-card" key={b.band} style={{ ["--band" as any]: meta.color }}>
              <div className="risk-card-top">
                <span className="risk-band-name">{b.band} risk</span>
                <Pill tone={meta.tone as any}>{meta.desc}</Pill>
              </div>
              <div className="risk-card-value">{num(b.customers)} <span>customers</span></div>
              <div className="risk-card-meta">
                <span>{pct(b.share_pct)} of base</span>
                <span className="dot-sep">·</span>
                <span>avg churn {pct(b.avg_churn_prob * 100, 0)}</span>
              </div>
              <div className="risk-card-foot">
                <span>Historic revenue</span>
                <strong>{gbpCompact(b.historic_revenue)}</strong>
              </div>
              <div className="risk-card-foot">
                <span>Avg predicted CLV</span>
                <strong>{gbp(b.avg_clv)}</strong>
              </div>
            </div>
          );
        })}
      </section>

      <section className="grid grid-2">
        <ChartCard title="Churn model comparison" subtitle="Holdout set (20% stratified split, n = 848) · higher AUC / PR-AUC is better">
          <ResponsiveContainer width="100%" height={230}>
            <BarChart data={churnRows} margin={{ top: 8, right: 8, left: -12, bottom: 0 }} barGap={4}>
              <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
              <XAxis dataKey="name" tick={{ fill: "#646A78", fontSize: 12 }} axisLine={false} tickLine={false} />
              <YAxis domain={[0, 1]} tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} />
              <Tooltip content={<ChartTooltip formatter={(v: number) => v.toFixed(4)} />} cursor={{ fill: "rgba(71,52,246,0.05)" }} />
              <Legend
                payload={[
                  { value: "ROC-AUC (best: teal)", type: "square", color: "#4734F6" },
                  { value: "PR-AUC (best: amber)", type: "square", color: "#F8AF1C" },
                ]}
                wrapperStyle={{ fontSize: 12, color: "#646A78" }}
              />
              <Bar dataKey="roc_auc" name="ROC-AUC" radius={[5, 5, 0, 0]} maxBarSize={38}>
                {churnRows.map((r, i) => (
                  <Cell key={i} fill={r.isBest ? "#3B9181" : "rgba(71,52,246,0.65)"} />
                ))}
              </Bar>
              <Bar dataKey="pr_auc" name="PR-AUC" radius={[5, 5, 0, 0]} maxBarSize={38}>
                {churnRows.map((r, i) => (
                  <Cell key={i} fill={r.isBest ? "#F8AF1C" : "rgba(248,175,28,0.4)"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <div className="table-wrap mt-sm">
            <table className="table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th className="num">ROC-AUC</th>
                  <th className="num">PR-AUC</th>
                  <th className="num">Brier</th>
                  <th className="num">Recall@20%</th>
                </tr>
              </thead>
              <tbody>
                {churnRows.map((r) => (
                  <tr key={r.name} className={r.isBest ? "row-best" : ""}>
                    <td className="strong">
                      {r.name} {r.isBest && <span className="tag tag-good">selected</span>}
                    </td>
                    <td className="num strong">{r.roc_auc.toFixed(4)}</td>
                    <td className="num">{r.pr_auc.toFixed(4)}</td>
                    <td className="num">{r.brier.toFixed(4)}</td>
                    <td className="num">{pct(r.recall_top20pct * 100, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <InfoNote>
            A regularised logistic regression edges out the gradient-boosted trees on holdout AUC (0.788 vs 0.784), so the simpler,
            more interpretable model is deployed. The gap is small — either would be defensible.
          </InfoNote>
        </ChartCard>

        <ChartCard title="Is the churn probability calibrated?" subtitle="Holdout test customers grouped into 5 equal bins by predicted risk · predicted vs actual churn rate">
          <ResponsiveContainer width="100%" height={250}>
            <BarChart data={calibrationRows} margin={{ top: 8, right: 8, left: -8, bottom: 0 }} barGap={4}>
              <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
              <XAxis dataKey="label" tick={{ fill: "#646A78", fontSize: 12 }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v) => `${v}%`} />
              <Tooltip content={<ChartTooltip formatter={(v: number) => `${v.toFixed(1)}%`} />} cursor={{ fill: "rgba(71,52,246,0.05)" }} />
              <Legend wrapperStyle={{ fontSize: 12, color: "#646A78" }} />
              <Bar dataKey="predicted_pct" name="Predicted" fill="rgba(71,52,246,0.8)" radius={[5, 5, 0, 0]} maxBarSize={30} />
              <Bar dataKey="actual_pct" name="Actual churn" fill="#3B9181" radius={[5, 5, 0, 0]} maxBarSize={30} />
            </BarChart>
          </ResponsiveContainer>
          <div className="table-wrap mt-sm">
            <table className="table">
              <thead>
                <tr>
                  <th>Risk bin</th>
                  <th className="num">Customers</th>
                  <th className="num">Mean predicted</th>
                  <th className="num">Actual churn</th>
                </tr>
              </thead>
              <tbody>
                {churn.calibration.map((c) => (
                  <tr key={c.bin}>
                    <td className="strong">Q{c.bin} {c.bin === 1 ? "(lowest)" : c.bin === 5 ? "(highest)" : ""}</td>
                    <td className="num">{num(c.n)}</td>
                    <td className="num">{pct(c.mean_predicted * 100, 1)}</td>
                    <td className="num strong">{pct(c.actual_churn_rate * 100, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <InfoNote>
            Predicted probabilities track observed churn closely across the risk spectrum — important when scoring the live customer
            base rather than just ranking customers.
          </InfoNote>
        </ChartCard>
      </section>

      <section className="grid grid-2">
        <ChartCard title="What drives churn?" subtitle={`Top features of the ${shortModel(churn.best_model)} churn model (normalised importance, %)`}>
          <div className="imp-list">
            {churn.feature_importance.map((f, i) => (
              <div className="imp-row" key={f.feature}>
                <span className="imp-rank">{i + 1}</span>
                <span className="imp-name">{f.feature}</span>
                <div className="imp-track">
                  <div
                    className="imp-fill"
                    style={{
                      width: `${(f.importance_pct / churn.feature_importance[0].importance_pct) * 100}%`,
                      background: i < 3 ? "linear-gradient(90deg,#F43F5E,#F8AF1C)" : "rgba(71,52,246,0.8)",
                    }}
                  />
                </div>
                <span className="imp-val">{pct(f.importance_pct, 1)}</span>
              </div>
            ))}
          </div>
          <p className="fine-print">
            Recency and recent activity dominate: customers whose last order is far behind their normal buying rhythm are the most
            likely to lapse. Spend level matters less than <em>momentum</em> — which is why the model combines recency, order-rate and
            90-day activity features.
          </p>
        </ChartCard>

        <ChartCard title="CLV model comparison" subtitle="Holdout MAE — lower is better · two-part ratio model = P(active) × historic spend × predicted growth ratio">
          <ResponsiveContainer width="100%" height={230}>
            <BarChart data={clvRows} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 0 }}>
              <CartesianGrid stroke="rgba(22,18,16,0.07)" horizontal={false} />
              <XAxis type="number" tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v) => `£${v}`} />
              <YAxis type="category" dataKey="name" width={150} tick={{ fill: "#646A78", fontSize: 11 }} axisLine={false} tickLine={false} />
              <Tooltip content={<ChartTooltip formatter={(v: number) => gbp(v, 2)} />} cursor={{ fill: "rgba(71,52,246,0.05)" }} />
              <Bar dataKey="mae" name="MAE" radius={[0, 6, 6, 0]} maxBarSize={24}>
                {clvRows.map((r, i) => (
                  <Cell key={i} fill={r.isBest ? "#3B9181" : r.name.includes("baseline") || r.name.includes("x P(active)") ? "rgba(148,163,184,0.55)" : "rgba(71,52,246,0.75)"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <div className="table-wrap mt-sm">
            <table className="table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th className="num">MAE</th>
                  <th className="num">RMSE</th>
                  <th className="num">R²</th>
                  <th className="num">vs best</th>
                </tr>
              </thead>
              <tbody>
                {clvRows.map((r) => (
                  <tr key={r.name} className={r.isBest ? "row-best" : ""}>
                    <td className="strong">
                      {r.name} {r.isBest && <span className="tag tag-good">selected</span>}
                    </td>
                    <td className="num strong">{gbp(r.mae, 0)}</td>
                    <td className="num">{gbp(r.rmse, 0)}</td>
                    <td className="num">{r.r2?.toFixed(3)}</td>
                    <td className="num muted">{r.isBest ? "—" : `+${gbp(r.mae - bestClv.mae, 0)}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <InfoNote>{clv.method}</InfoNote>
        </ChartCard>
      </section>

      <section className="grid grid-2">
        <ChartCard title="Average predicted CLV by segment" subtitle="12-month future spend estimate — Champions carry the highest expected value">
          <ResponsiveContainer width="100%" height={250}>
            <BarChart data={segClv} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
              <XAxis dataKey="segment" tick={{ fill: "#646A78", fontSize: 11 }} axisLine={false} tickLine={false} interval={0} tickFormatter={(v: string) => v.replace("Occasional / Regulars", "Occasional").replace("Loyal Customers", "Loyal")} />
              <YAxis tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v) => `£${v}`} width={48} />
              <Tooltip content={<ChartTooltip formatter={(v: number) => gbp(v, 0)} />} cursor={{ fill: "rgba(71,52,246,0.05)" }} />
              <Bar dataKey="avg_clv" name="Avg predicted CLV" radius={[6, 6, 0, 0]} maxBarSize={46}>
                {segClv.map((s, i) => (
                  <Cell key={i} fill={segPalette[s.segment] ?? "#B4BDCA"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <div className="table-wrap mt-sm">
            <table className="table">
              <thead>
                <tr>
                  <th>Segment</th>
                  <th className="num">Customers</th>
                  <th className="num">Avg CLV</th>
                  <th className="num">Avg historic spend</th>
                  <th className="num">Avg churn prob</th>
                </tr>
              </thead>
              <tbody>
                {segClv.map((s) => (
                  <tr key={s.segment}>
                    <td className="strong"><span className="seg-dot" style={{ background: segPalette[s.segment] ?? "#B4BDCA" }} /> {s.segment}</td>
                    <td className="num">{num(s.customers)}</td>
                    <td className="num strong">{gbp(s.avg_clv)}</td>
                    <td className="num">{gbp(s.avg_hist_monetary)}</td>
                    <td className="num">{pct(s.avg_churn_prob * 100, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </ChartCard>

        <ChartCard title="What drives predicted CLV?" subtitle="Feature importance of the growth-ratio model (LightGBM gain share, %)">
          <div className="imp-list">
            {clv.feature_importance.map((f, i) => (
              <div className="imp-row" key={f.feature}>
                <span className="imp-rank">{i + 1}</span>
                <span className="imp-name">{f.feature}</span>
                <div className="imp-track">
                  <div
                    className="imp-fill"
                    style={{
                      width: `${(f.importance_pct / clv.feature_importance[0].importance_pct) * 100}%`,
                      background: i < 3 ? "linear-gradient(90deg,#3B9181,#3B82F6)" : "rgba(71,52,246,0.8)",
                    }}
                  />
                </div>
                <span className="imp-val">{pct(f.importance_pct, 1)}</span>
              </div>
            ))}
          </div>
          <InfoNote>
            <strong>How CLV is estimated:</strong> first, P(active next 12 months) is predicted by the churn model. A LightGBM regressor
            trained only on customers who stayed active estimates their <em>growth ratio</em> (future 12-month spend ÷ historic spend).{" "}
            <strong>CLV = P(active) × historic spend × growth ratio</strong>. This mirrors observed spend far better than fitting a
            single regressor on zero-inflated future spend.
          </InfoNote>
        </ChartCard>
      </section>

      <section className="grid grid-2">
        <ChartCard title="Highest churn risk" subtitle="Top 12 customers by predicted churn probability — verify before contacting; some are long-lapsed">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th>Segment</th>
                  <th className="num">Churn risk</th>
                  <th className="num">Predicted CLV</th>
                  <th className="num">Historic spend</th>
                  <th className="num">Recency</th>
                </tr>
              </thead>
              <tbody>
                {data.top_risk.slice(0, 12).map((c) => (
                  <tr key={c.customer_id}>
                    <td className="strong">#{c.customer_id}<div className="cell-sub">{c.country}</div></td>
                    <td className="muted">{c.segment}</td>
                    <td className="num">
                      <div className="risk-cell">
                        <MiniBar value={c.churn_prob * 100} color={c.churn_prob >= 0.75 ? "#F43F5E" : "#F8AF1C"} />
                        <span>{pct(c.churn_prob * 100, 0)}</span>
                      </div>
                    </td>
                    <td className="num">{gbp(c.clv_pred)}</td>
                    <td className="num">{gbp(c.monetary)}</td>
                    <td className="num">{num(c.recency_days)}d</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </ChartCard>

        <ChartCard title="Highest predicted CLV" subtitle="Top 12 customers by expected 12-month spend — protect these relationships">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th>Segment</th>
                  <th className="num">Predicted CLV</th>
                  <th className="num">Churn prob</th>
                  <th className="num">Historic spend</th>
                  <th className="num">Orders</th>
                </tr>
              </thead>
              <tbody>
                {data.top_clv.slice(0, 12).map((c) => (
                  <tr key={c.customer_id}>
                    <td className="strong">#{c.customer_id}<div className="cell-sub">{c.country}</div></td>
                    <td className="muted">{c.segment}</td>
                    <td className="num strong">{gbp(c.clv_pred)}</td>
                    <td className="num"><Pill tone={riskTone(c.churn_prob)}>{pct(c.churn_prob * 100, 0)}</Pill></td>
                    <td className="num">{gbp(c.monetary)}</td>
                    <td className="num">{num(c.frequency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </ChartCard>
      </section>

      <ChartCard
        title="Priority win-back targets"
        subtitle="High-value customers with churn probability ≥ 60% and above-median historic spend, ranked by predicted CLV — the best list for a retention campaign"
        right={<Pill tone="warn"><Flame size={12} /> {data.priority_winback_targets.length} priority accounts</Pill>}
      >
        <div className="winback-grid">
          {data.priority_winback_targets.map((c) => (
            <div className="winback-card" key={c.customer_id}>
              <div className="winback-head">
                <strong>#{c.customer_id}</strong>
                <Pill tone={riskTone(c.churn_prob)}>{pct(c.churn_prob * 100, 0)} churn</Pill>
              </div>
              <div className="winback-seg">{c.segment}</div>
              <div className="winback-stats">
                <div><span>Predicted CLV</span><strong>{gbp(c.clv_pred)}</strong></div>
                <div><span>Historic spend</span><strong>{gbp(c.monetary)}</strong></div>
                <div><span>Last order</span><strong>{num(c.recency_days)}d ago</strong></div>
              </div>
            </div>
          ))}
        </div>
      </ChartCard>

      <CustomerExplorer />
    </div>
  );
}

function CustomerExplorer() {
  const filters = useApi<CustomerFilters>("/api/customers/filters");
  const [segment, setSegment] = useState("");
  const [risk, setRisk] = useState("");
  const [minChurn, setMinChurn] = useState(0);
  const [sort, setSort] = useState("clv_pred");
  const [order, setOrder] = useState<"asc" | "desc">("desc");
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const limit = 10;

  useEffect(() => {
    setPage(0);
  }, [segment, risk, minChurn, sort, order, search]);

  const query = useMemo(() => {
    const p = new URLSearchParams();
    if (segment) p.set("segment", segment);
    if (risk) p.set("risk_band", risk);
    if (minChurn > 0) p.set("min_churn", String(minChurn));
    if (search) p.set("search", search);
    p.set("sort", sort);
    p.set("order", order);
    p.set("limit", String(limit));
    p.set("offset", String(page * limit));
    return `/api/customers?${p.toString()}`;
  }, [segment, risk, minChurn, search, sort, order, page]);

  const { data: list, loading: listLoading, error: listError, reload } = useApi<CustomerList>(query);
  const [detailId, setDetailId] = useState<number | null>(null);

  const total = list?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / limit));

  const applySearch = (e: React.FormEvent) => {
    e.preventDefault();
    setSearch(searchInput.trim());
  };

  return (
    <ChartCard
      title="Customer explorer"
      subtitle="Search and filter all scored customers — click a row to see the full profile behind its score"
      right={<Pill tone="teal">{num(total)} matching customers</Pill>}
    >
      <div className="explorer-controls">
        <div className="field">
          <label>Segment</label>
          <select value={segment} onChange={(e) => setSegment(e.target.value)}>
            <option value="">All segments</option>
            {(filters.data?.segments ?? []).map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>Risk band</label>
          <select value={risk} onChange={(e) => setRisk(e.target.value)}>
            <option value="">All risk bands</option>
            {(filters.data?.risk_bands ?? []).map((b) => (
              <option key={b} value={b}>{b}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>Min churn {pct(minChurn * 100, 0)}</label>
          <input type="range" min={0} max={0.95} step={0.05} value={minChurn} onChange={(e) => setMinChurn(Number(e.target.value))} />
        </div>
        <div className="field">
          <label>Sort by</label>
          <select value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="clv_pred">Predicted CLV</option>
            <option value="churn_prob">Churn probability</option>
            <option value="monetary">Historic spend</option>
            <option value="recency_days">Recency</option>
            <option value="frequency">Order frequency</option>
            <option value="avg_order_value">Avg order value</option>
          </select>
        </div>
        <div className="field">
          <label>Direction</label>
          <select value={order} onChange={(e) => setOrder(e.target.value as "asc" | "desc")}>
            <option value="desc">High → low</option>
            <option value="asc">Low → high</option>
          </select>
        </div>
        <form className="field field-search" onSubmit={applySearch}>
          <label>Search customer ID or country</label>
          <div className="search-wrap">
            <Search size={14} />
            <input type="text" placeholder="e.g. 17850 or United Kingdom" value={searchInput} onChange={(e) => setSearchInput(e.target.value)} />
            <button type="submit" className="btn btn-sm">Find</button>
          </div>
        </form>
      </div>

      {listError && <ErrorBlock message={listError} onRetry={reload} />}
      {listLoading && !list && <LoadingBlock label="Loading customers…" />}
      {list && list.items.length === 0 && <EmptyBlock message="No customers match these filters — try relaxing them." />}
      {list && list.items.length > 0 && (
        <>
          <div className={`table-wrap ${listLoading ? "dim" : ""}`}>
            <table className="table table-click">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th>Country</th>
                  <th>Segment</th>
                  <th>Risk band</th>
                  <th className="num">Churn prob</th>
                  <th className="num">Predicted CLV</th>
                  <th className="num">Historic spend</th>
                  <th className="num">Orders</th>
                  <th className="num">Recency</th>
                </tr>
              </thead>
              <tbody>
                {list.items.map((c) => (
                  <tr key={c.customer_id} onClick={() => setDetailId(c.customer_id)}>
                    <td className="strong">#{c.customer_id}</td>
                    <td className="muted">{c.country}</td>
                    <td>{c.segment}</td>
                    <td><Pill tone={riskTone(c.churn_prob)}>{c.risk_band ?? riskLabel(c.churn_prob)}</Pill></td>
                    <td className="num">{pct(c.churn_prob * 100, 1)}</td>
                    <td className="num strong">{gbp(c.clv_pred)}</td>
                    <td className="num">{gbp(c.monetary)}</td>
                    <td className="num">{num(c.frequency)}</td>
                    <td className="num">{num(c.recency_days)}d</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pager">
            <span className="muted">
              Showing {num(page * limit + 1)}–{num(Math.min(total, (page + 1) * limit))} of {num(total)}
            </span>
            <div className="pager-btns">
              <button className="btn btn-sm" disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
                <ChevronLeft size={14} /> Prev
              </button>
              <span className="pager-page">{page + 1} / {pages}</span>
              <button className="btn btn-sm" disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>
                Next <ChevronRight size={14} />
              </button>
            </div>
          </div>
        </>
      )}

      {detailId !== null && <CustomerDrawer id={detailId} onClose={() => setDetailId(null)} />}
    </ChartCard>
  );
}

function CustomerDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const { data, loading, error } = useApi<CustomerRow>(`/api/customers/${id}`);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <div>
            <div className="drawer-kicker">Customer profile</div>
            <h3>{data ? `#${data.customer_id}` : `#${id}`}</h3>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="Close customer profile"><X size={18} /></button>
        </div>
        {loading && !data && <LoadingBlock label="Loading profile…" />}
        {error && <ErrorBlock message={error} />}
        {data && (
          <div className="drawer-body">
            <div className="drawer-tags">
              <Pill tone="teal">{data.segment}</Pill>
              <Pill tone={riskTone(data.churn_prob)}>{riskLabel(data.churn_prob)} churn risk</Pill>
              <span className="muted">{data.country}</span>
            </div>
            <div className="drawer-scores">
              <div className="drawer-score">
                <span>Churn probability</span>
                <strong>{pct(data.churn_prob * 100, 1)}</strong>
                <MiniBar value={data.churn_prob * 100} color={data.churn_prob >= 0.5 ? "#F43F5E" : "#3B9181"} height={8} />
              </div>
              <div className="drawer-score">
                <span>Predicted 12-month CLV</span>
                <strong>{gbp(data.clv_pred)}</strong>
                <MiniBar value={data.clv_to_monetary ? Math.min(100, data.clv_to_monetary * 50) : 0} color="#4734F6" height={8} />
                <small>{data.clv_to_monetary ? `${num(data.clv_to_monetary * 100, 0)}% of historic spend` : ""}</small>
              </div>
            </div>
            <div className="drawer-section-title">RFM profile</div>
            <div className="drawer-rfm">
              {[
                ["Recency", `${num(data.recency_days)} days`, data.r_score],
                ["Frequency", `${num(data.frequency)} orders`, data.f_score],
                ["Monetary", gbp(data.monetary), data.m_score],
              ].map(([label, val, score]) => (
                <div key={label as string} className="drawer-rfm-row">
                  <span>{label}</span>
                  <strong>{val}</strong>
                  <span className="rfm-chip">score {score ?? "–"} / 5</span>
                </div>
              ))}
            </div>
            <div className="drawer-section-title">Behaviour</div>
            <dl className="drawer-facts">
              <div><dt>Avg order value</dt><dd>{data.avg_order_value != null ? gbp(data.avg_order_value, 2) : "—"}</dd></div>
              <div><dt>Units purchased</dt><dd>{num(data.total_units ?? 0)}</dd></div>
              <div><dt>Unique products</dt><dd>{num(data.n_products ?? 0)}</dd></div>
              <div><dt>Tenure</dt><dd>{data.tenure_days != null ? `${num(data.tenure_days)} days` : "—"}</dd></div>
              <div><dt>Active months</dt><dd>{data.active_months != null ? num(data.active_months) : "—"}</dd></div>
              <div><dt>Orders last 90 days</dt><dd>{num(data.orders_last_90d ?? 0)}</dd></div>
              <div><dt>Spend last 90 days</dt><dd>{gbp(data.spend_last_90d ?? 0)}</dd></div>
              <div><dt>Market</dt><dd>{data.is_uk ? "UK" : "International"}</dd></div>
            </dl>
            {data.churn_prob >= 0.5 && (data.segment === "Champions" || data.segment === "Loyal Customers") && (
              <InfoNote>
                <strong>Read both signals together:</strong> this customer&apos;s historic RFM profile places them in{" "}
                {data.segment}, but the churn model predicts a {pct(data.churn_prob * 100, 0)} chance of lapsing. The segment
                describes past value; the churn score reflects recent inactivity. Treat them as high-value / high-risk and lead
                with a personal win-back, not a routine perk.
              </InfoNote>
            )}
            {data.segment_meta && (
              <div className="drawer-action" style={{ borderColor: `${data.segment_meta.color}55` }}>
                <div className="drawer-action-title" style={{ color: data.segment_meta.color }}>
                  Recommended action — {data.segment_meta.name}
                </div>
                <p>{data.segment_meta.action}</p>
              </div>
            )}
            <div className="drawer-foot">
              <ArrowRight size={13} /> Scores are model estimates from purchase history up to the data snapshot; use as decision support,
              not certainty.
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}
