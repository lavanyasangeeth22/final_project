import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Activity,
  BrainCircuit,
  CheckCircle2,
  Database,
  FlaskConical,
  GitBranch,
  ShieldCheck,
  Tags,
  TrendingUp,
  UserMinus,
  Users,
  Wallet,
} from "lucide-react";
import { useApi } from "../api";
import type { Insights } from "../types";
import { gbp, gbpCompact, num, pct } from "../format";
import { ChartCard, ChartTooltip, ErrorBlock, InfoNote, LoadingBlock, Pill } from "../components/ui";

const fmtModel = (s: string) => s.replace(" (baseline)", "");

export default function InsightsPage() {
  const { data, loading, error, reload } = useApi<Insights>("/api/insights");
  if (loading && !data) return <LoadingBlock label="Loading model documentation…" />;
  if (error) return <ErrorBlock message={error} onRetry={reload} />;
  if (!data) return null;

  const { forecast, segmentation, churn, clv, elasticity, data: d } = data;
  const churnRows = Object.entries(churn.comparison).map(([name, m]) => ({ name: fmtModel(name), ...m, best: name === churn.best_model }));
  const clvRows = Object.entries(clv.comparison).map(([name, m]) => ({ name, ...m, best: name === clv.best_model }));
  const fcRows = Object.entries(forecast.comparison)
    .map(([name, m]) => ({ name, ...m }))
    .sort((a, b) => (a.wmape ?? 0) - (b.wmape ?? 0));
  const bestFcWmape = fcRows[0]?.wmape ?? 0;
  const seriesRows = Object.entries(forecast.per_series_metrics)
    .map(([name, m]) => ({ name, ...m }))
    .sort((a, b) => a.wmape - b.wmape);
  const maxSeriesWmape = Math.max(...seriesRows.map((r) => r.wmape));
  const bestClf = churn.comparison[churn.best_model];
  const bestClv = clv.comparison[clv.best_model];
  const elSorted = [...elasticity.by_category].sort((a, b) => a.elasticity - b.elasticity);
  const elChart = elSorted.map((c) => ({
    category: c.category,
    abs: Math.abs(c.elasticity),
    elasticity: c.elasticity,
  }));
  const q = d.quality;

  return (
    <div className="page">
      <section className="model-grid">
        <article className="model-card">
          <div className="model-card-head">
            <span className="model-icon teal"><TrendingUp size={18} /></span>
            <div>
              <h3>Demand Forecast</h3>
              <span className="model-badge">{fmtModel(forecast.best_model)}</span>
            </div>
          </div>
          <div className="model-big">{pct(forecast.total_metrics.wmape, 2)} <span>test WMAPE</span></div>
          <div className="model-rows">
            <div><span>Seasonal naive baseline</span><strong>{pct(fcRows.find((r) => r.name.startsWith("Seasonal Naive"))?.wmape ?? 0, 2)}</strong></div>
            <div><span>Holdout window</span><strong>{forecast.holdout.weeks} weeks</strong></div>
            <div><span>Forecast horizon</span><strong>{forecast.future_horizon_weeks} weeks</strong></div>
          </div>
          <p className="model-desc">
            Direct multi-horizon gradient boosting (XGBoost) pooled across Total + 11 categories, using lags, rolling stats, week-of-year
            seasonality and same-week-last-year revenue. 80% prediction bands from LightGBM quantile models.
          </p>
        </article>

        <article className="model-card">
          <div className="model-card-head">
            <span className="model-icon indigo"><Users size={18} /></span>
            <div>
              <h3>Segmentation</h3>
              <span className="model-badge">K-Means · k = {segmentation.k}</span>
            </div>
          </div>
          <div className="model-big">{segmentation.silhouette.toFixed(3)} <span>silhouette</span></div>
          <div className="model-rows">
            <div><span>Customers clustered</span><strong>{num(segmentation.total_customers)}</strong></div>
            <div><span>Segments</span><strong>{segmentation.segments.length}</strong></div>
            <div><span>Champions revenue share</span><strong>{pct(segmentation.segments.find((s) => s.name === "Champions")?.revenue_share_pct ?? 0)}</strong></div>
          </div>
          <p className="model-desc">
            Standardised log-frequency, log-monetary and recency clustered with K-Means; RFM quintile scores (1–5) computed per customer
            to profile and name each segment.
          </p>
        </article>

        <article className="model-card">
          <div className="model-card-head">
            <span className="model-icon rose"><UserMinus size={18} /></span>
            <div>
              <h3>Churn Prediction</h3>
              <span className="model-badge">{fmtModel(churn.best_model)}</span>
            </div>
          </div>
          <div className="model-big">{bestClf.roc_auc.toFixed(3)} <span>holdout ROC-AUC</span></div>
          <div className="model-rows">
            <div><span>PR-AUC</span><strong>{bestClf.pr_auc.toFixed(3)}</strong></div>
            <div><span>Brier score</span><strong>{bestClf.brier.toFixed(3)}</strong></div>
            <div><span>Recall @ top 20%</span><strong>{pct(bestClf.recall_top20pct * 100, 1)}</strong></div>
          </div>
          <p className="model-desc">
            Predicts probability a customer makes no purchase in the next 12 months. 20 behavioural features observed before
            2010-12-01, labels from Dec 2010 – Nov 2011; stratified 80/20 holdout.
          </p>
        </article>

        <article className="model-card">
          <div className="model-card-head">
            <span className="model-icon amber"><Wallet size={18} /></span>
            <div>
              <h3>Customer Lifetime Value</h3>
              <span className="model-badge">{clv.best_model}</span>
            </div>
          </div>
          <div className="model-big">{gbp(bestClv.mae, 0)} <span>holdout MAE</span></div>
          <div className="model-rows">
            <div><span>Historic-spend baseline MAE</span><strong>{gbp(clv.comparison["Historic spend baseline"].mae, 0)}</strong></div>
            <div><span>R²</span><strong>{bestClv.r2?.toFixed(3)}</strong></div>
            <div><span>Portfolio predicted CLV</span><strong>{gbpCompact(clv.total_predicted_clv)}</strong></div>
          </div>
          <p className="model-desc">
            Two-part model: P(active next 12 months) from the churn classifier × historic spend × growth ratio predicted by a LightGBM
            model trained only on retained customers.
          </p>
        </article>

        <article className="model-card">
          <div className="model-card-head">
            <span className="model-icon sky"><Tags size={18} /></span>
            <div>
              <h3>Price Elasticity</h3>
              <span className="model-badge">Item fixed effects</span>
            </div>
          </div>
          <div className="model-big">{elasticity.overall.elasticity.toFixed(2)} <span>overall elasticity</span></div>
          <div className="model-rows">
            <div><span>Items with price variation</span><strong>{num(elasticity.overall.n_items)}</strong></div>
            <div><span>Item-weeks observed</span><strong>{num(elasticity.overall.n_obs)}</strong></div>
            <div><span>t-statistic</span><strong>{elasticity.overall.t_stat?.toFixed(1)}</strong></div>
          </div>
          <p className="model-desc">
            Within-item log-log regression: log(weekly units) ~ log(average price), identified purely from price changes of the
            <em> same product</em> over time. All 11 category estimates are high-confidence.
          </p>
        </article>
      </section>

      <section className="grid grid-2">
        <ChartCard title="Forecast backtest — model comparison" subtitle="Total weekly revenue · last 12 weeks held out · lower WMAPE is better">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th className="num">WMAPE</th>
                  <th className="num">MAE</th>
                  <th className="num">RMSE</th>
                </tr>
              </thead>
              <tbody>
                {fcRows.map((r) => (
                  <tr key={r.name} className={r.name === forecast.best_model ? "row-best" : ""}>
                    <td className="strong">
                      {r.name} {r.name === forecast.best_model && <span className="tag tag-good">selected</span>}
                    </td>
                    <td className="num strong">{pct(r.wmape ?? 0, 2)}</td>
                    <td className="num">{gbp(r.mae)}</td>
                    <td className="num">{gbp(r.rmse)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <InfoNote>
            The ML models beat the seasonal-naive baseline by ~2.7 WMAPE points and the moving-average baseline by ~30 points. The
            improvement is consistent across random seeds; unstable tree settings (small leaf counts with column subsampling) were
            rejected during validation.
          </InfoNote>
        </ChartCard>

        <ChartCard title="Forecast accuracy by category" subtitle="Backtest WMAPE of the selected model per series">
          <div className="hbars-compact">
            {seriesRows.map((r) => (
              <div className="hbar-row" key={r.name}>
                <span className="hbar-label">{r.name}</span>
                <div className="hbar-track">
                  <div
                    className="hbar-fill"
                    style={{
                      width: `${Math.max(3, (r.wmape / maxSeriesWmape) * 100)}%`,
                      background: r.name === "Total" ? "linear-gradient(90deg,#2dd4bf,#38bdf8)" : r.wmape <= 25 ? "rgba(129,140,248,0.8)" : "rgba(245,158,11,0.8)",
                    }}
                  />
                </div>
                <span className="hbar-val">{pct(r.wmape, 1)}</span>
              </div>
            ))}
          </div>
          <p className="fine-print">
            Total revenue backtest error is {pct(bestFcWmape, 2)}; small, lumpy categories (e.g. Bath &amp; Beauty, Toys &amp; Games)
            are inherently harder to forecast at weekly granularity.
          </p>
        </ChartCard>
      </section>

      <section className="grid grid-2">
        <ChartCard title="Churn classifier — holdout metrics" subtitle={`20% stratified holdout (n = ${data.churn.modeling_setup.test_customers}) · positive class = no purchase in next 12 months`}>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th className="num">ROC-AUC</th>
                  <th className="num">PR-AUC</th>
                  <th className="num">Brier</th>
                  <th className="num">Recall@20%</th>
                  <th className="num">Accuracy</th>
                </tr>
              </thead>
              <tbody>
                {churnRows.map((r) => (
                  <tr key={r.name} className={r.best ? "row-best" : ""}>
                    <td className="strong">
                      {r.name} {r.best && <span className="tag tag-good">selected</span>}
                    </td>
                    <td className="num strong">{r.roc_auc.toFixed(4)}</td>
                    <td className="num">{r.pr_auc.toFixed(4)}</td>
                    <td className="num">{r.brier.toFixed(4)}</td>
                    <td className="num">{pct(r.recall_top20pct * 100, 1)}</td>
                    <td className="num">{pct(r.accuracy * 100, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <InfoNote>
            Design: features come from <strong>{data.churn.modeling_setup.feature_window}</strong>; outcomes are measured in{" "}
            <strong>{data.churn.modeling_setup.label_window}</strong>. No future information leaks into the features — the cutoff
            design mirrors how the model is deployed (predict the next 12 months from history up to today).
          </InfoNote>
        </ChartCard>

        <ChartCard title="CLV regressor — holdout metrics" subtitle={`80/20 split of customers active before the cutoff (n = ${data.churn.modeling_setup.test_customers})`}>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th className="num">MAE</th>
                  <th className="num">RMSE</th>
                  <th className="num">R²</th>
                </tr>
              </thead>
              <tbody>
                {clvRows.map((r) => (
                  <tr key={r.name} className={r.best ? "row-best" : ""}>
                    <td className="strong">
                      {r.name} {r.best && <span className="tag tag-good">selected</span>}
                    </td>
                    <td className="num strong">{gbp(r.mae, 0)}</td>
                    <td className="num">{gbp(r.rmse, 0)}</td>
                    <td className="num">{r.r2?.toFixed(3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="feature-list">
            <div className="feature-list-title">Model inputs ({data.churn.modeling_setup.features.length})</div>
            <div className="tag-cloud">
              {data.churn.modeling_setup.features.map((f) => (
                <span className="tag" key={f}>{f}</span>
              ))}
            </div>
          </div>
        </ChartCard>
      </section>

      <section className="grid grid-2">
        <ChartCard title="Churn feature importance" subtitle="Share of model importance (%)">
          <div className="imp-list">
            {churn.feature_importance.map((f, i) => (
              <div className="imp-row" key={f.feature}>
                <span className="imp-rank">{i + 1}</span>
                <span className="imp-name">{f.feature}</span>
                <div className="imp-track">
                  <div className="imp-fill" style={{ width: `${(f.importance_pct / churn.feature_importance[0].importance_pct) * 100}%`, background: "linear-gradient(90deg,#fb7185,#f59e0b)" }} />
                </div>
                <span className="imp-val">{pct(f.importance_pct, 1)}</span>
              </div>
            ))}
          </div>
        </ChartCard>
        <ChartCard title="CLV feature importance" subtitle="Share of gain in the growth-ratio model (%)">
          <div className="imp-list">
            {clv.feature_importance.map((f, i) => (
              <div className="imp-row" key={f.feature}>
                <span className="imp-rank">{i + 1}</span>
                <span className="imp-name">{f.feature}</span>
                <div className="imp-track">
                  <div className="imp-fill" style={{ width: `${(f.importance_pct / clv.feature_importance[0].importance_pct) * 100}%`, background: "linear-gradient(90deg,#2dd4bf,#38bdf8)" }} />
                </div>
                <span className="imp-val">{pct(f.importance_pct, 1)}</span>
              </div>
            ))}
          </div>
        </ChartCard>
      </section>

      <section className="grid grid-1-2">
        <ChartCard title="Segmentation quality by k" subtitle="Silhouette score across candidate cluster counts">
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={segmentation.silhouette_by_k} margin={{ top: 10, right: 8, left: -16, bottom: 0 }}>
              <CartesianGrid stroke="rgba(148,163,184,0.10)" vertical={false} />
              <XAxis dataKey="k" tick={{ fill: "#8494ad", fontSize: 12 }} axisLine={false} tickLine={false} tickFormatter={(v) => `k=${v}`} />
              <YAxis domain={[0.25, 0.45]} tick={{ fill: "#8494ad", fontSize: 11 }} axisLine={false} tickLine={false} />
              <Tooltip content={<ChartTooltip formatter={(v: number) => v.toFixed(3)} />} cursor={{ fill: "rgba(148,163,184,0.07)" }} />
              <Bar dataKey="silhouette" name="Silhouette" radius={[6, 6, 0, 0]} maxBarSize={46}>
                {segmentation.silhouette_by_k.map((d) => (
                  <Cell key={d.k} fill={d.k === segmentation.k ? "#2dd4bf" : "rgba(129,140,248,0.55)"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <p className="fine-print">
            k=3 maximises silhouette; k={segmentation.k} (silhouette {segmentation.silhouette.toFixed(3)}) is the largest k within 0.05
            of the maximum, chosen so that each segment maps to a distinct marketing action.
          </p>
        </ChartCard>

        <ChartCard title="Segment composition" subtitle="Customers, spend and value concentration by segment">
          <div className="table-wrap">
            <table className="table table-compact">
              <thead>
                <tr>
                  <th>Segment</th>
                  <th className="num">Customers</th>
                  <th className="num">Revenue</th>
                  <th className="num">Rev share</th>
                  <th className="num">Avg spend</th>
                  <th className="num">Avg recency</th>
                </tr>
              </thead>
              <tbody>
                {segmentation.segments.map((s) => (
                  <tr key={s.name}>
                    <td className="strong"><span className="seg-dot" style={{ background: s.color }} /> {s.name}</td>
                    <td className="num">{num(s.customers)} <span className="muted">({pct(s.share_pct, 0)})</span></td>
                    <td className="num">{gbpCompact(s.revenue)}</td>
                    <td className="num strong">{pct(s.revenue_share_pct)}</td>
                    <td className="num">{gbp(s.avg_monetary)}</td>
                    <td className="num">{num(s.avg_recency_days, 0)}d</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </ChartCard>
      </section>

      <ChartCard
        title="Price elasticity by category"
        subtitle="Within-item fixed-effects estimate of how unit demand responds to a 1% price change · longer bar = more price-sensitive · all categories have |ε| > 1 and are statistically strong (t < −3)"
        right={<Pill tone="teal">Overall ε = {elasticity.overall.elasticity.toFixed(2)} · SE {elasticity.overall.se?.toFixed(3)}</Pill>}
      >
        <div className="grid grid-1-1">
          <ResponsiveContainer width="100%" height={340}>
            <BarChart data={elChart} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 0 }}>
              <CartesianGrid stroke="rgba(148,163,184,0.10)" horizontal={false} />
              <XAxis
                type="number"
                domain={[0, 2.6]}
                ticks={[0, 0.5, 1, 1.5, 2, 2.5]}
                tickFormatter={(v: number) => v.toFixed(1)}
                tick={{ fill: "#8494ad", fontSize: 11 }}
                axisLine={false}
                tickLine={false}
              />
              <YAxis type="category" dataKey="category" width={134} tick={{ fill: "#b6c2d4", fontSize: 11 }} axisLine={false} tickLine={false} />
              <Tooltip
                content={
                  <ChartTooltip
                    labelFormatter={(name: string) => name}
                    formatter={(_v: number, p: any) => `ε = ${p?.payload?.elasticity?.toFixed(3)}`}
                  />
                }
                cursor={{ fill: "rgba(148,163,184,0.07)" }}
              />
              <Bar dataKey="abs" name="Price elasticity" radius={[0, 6, 6, 0]} maxBarSize={18}>
                {elChart.map((c, i) => (
                  <Cell key={c.category} fill={i % 2 === 0 ? "#2dd4bf" : "#38bdf8"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Category</th>
                  <th className="num">Elasticity</th>
                  <th className="num">t-stat</th>
                  <th className="num">Items</th>
                  <th className="num">Item-weeks</th>
                  <th>Confidence</th>
                </tr>
              </thead>
              <tbody>
                {elSorted.map((c) => (
                  <tr key={c.category}>
                    <td className="strong">{c.category}</td>
                    <td className="num strong">{c.elasticity.toFixed(3)}</td>
                    <td className="num">{c.t_stat?.toFixed(1)}</td>
                    <td className="num">{num(c.n_items)}</td>
                    <td className="num">{num(c.n_obs)}</td>
                    <td><Pill tone={c.confidence === "high" ? "good" : c.confidence === "medium" ? "warn" : "neutral"}>{c.confidence}</Pill></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <InfoNote>
          <strong>Method:</strong> {elasticity.method}. Each item's weekly units are regressed on its average selling price after
          removing item means, so stable differences between products (e.g. expensive vs cheap lines) cannot bias the estimate.
          Elasticities are clipped to [−4, −0.5] for the simulator. <strong>Assumption:</strong> constant elasticity within each
          category; cross-category and competitor effects are ignored.
        </InfoNote>
      </ChartCard>

      <section className="grid grid-2">
        <ChartCard title="Data pipeline & quality" subtitle="UCI Online Retail II → cleaned transaction table → analytics tables">
          <div className="funnel-list">
            <div className="funnel-row"><span>Raw rows (both year sheets)</span><strong>{num(q.rows_raw)}</strong></div>
            <div className="funnel-row minus"><span>Exact duplicates removed</span><strong>−{num(q.duplicates_removed)}</strong></div>
            <div className="funnel-row minus"><span>Cancellations / returns removed</span><strong>−{num(q.cancelled_removed)}</strong></div>
            <div className="funnel-row minus"><span>Non-product lines (postage, fees, adjustments)</span><strong>−{num(q.non_product_removed)}</strong></div>
            <div className="funnel-row minus"><span>Non-positive quantity</span><strong>−{num(q.nonpositive_qty_removed)}</strong></div>
            <div className="funnel-row minus"><span>Non-positive price</span><strong>−{num(q.nonpositive_price_removed)}</strong></div>
            <div className="funnel-row plus"><span>Clean transaction lines</span><strong>{num(q.rows_clean)}</strong></div>
          </div>
          <div className="data-notes">
            <div><Database size={14} /> <strong>Period:</strong> {d.kpis.date_start} → {d.kpis.date_end} · {num(d.kpis.total_orders)} orders · {num(d.kpis.total_customers)} identified customers</div>
            <div><Tags size={14} /> <strong>Categories:</strong> derived from product descriptions (11 keyword rules; 8% of revenue falls into "Other")</div>
            <div><Users size={14} /> <strong>Missing customer IDs:</strong> {num(q.missing_customer_rows_clean)} clean lines ({pct(q.missing_customer_revenue_share_pct)} of revenue) kept in revenue KPIs, excluded from customer models</div>
            <div><Activity size={14} /> <strong>Weeks:</strong> full 102-week grid; two post-Christmas closure weeks are zero-revenue</div>
          </div>
        </ChartCard>

        <ChartCard title="Limitations & responsible use" subtitle="What these models can and cannot tell you">
          <ul className="limit-list">
            <li>
              <ShieldCheck size={15} />
              <div><strong>No campaign / control data.</strong> The dataset contains no marketing treatments, so uplift cannot be
              estimated honestly. The targeting simulator is a transparent what-if calculator with explicit assumptions, not a trained
              causal model — validate with A/B tests before spending.</div>
            </li>
            <li>
              <FlaskConical size={15} />
              <div><strong>Constant-elasticity approximation.</strong> Price responses are averaged over observed price variation and
              extrapolated to discounts/increases; large moves (&gt; 25%) or competitor reactions may break the assumption.</div>
            </li>
            <li>
              <GitBranch size={15} />
              <div><strong>Category labels are heuristic.</strong> Product families are inferred from description keywords. About 8%
              of revenue is unclassified ("Other").</div>
            </li>
            <li>
              <BrainCircuit size={15} />
              <div><strong>Single-business snapshot.</strong> One UK-based online giftware wholesaler, Dec 2009 – Dec 2011. Seasonality
              and elasticities may not transfer to other retailers or periods.</div>
            </li>
            <li>
              <Wallet size={15} />
              <div><strong>Churn is behavioural, not contractual.</strong> "Churn" = no purchase in the next 12 months; some customers
              are simply infrequent buyers. CLV estimates are point projections with heavy-tailed errors — use ranges for decisions.</div>
            </li>
            <li>
              <Database size={15} />
              <div><strong>No demographics or margin data.</strong> Margins are user inputs in the simulator; real product costs would
              sharpen profit estimates.</div>
            </li>
          </ul>
        </ChartCard>
      </section>

      <div className="card repro-card">
        <div className="repro-title"><CheckCircle2 size={16} /> Reproducibility</div>
        <div className="repro-steps">
          <code>.venv\Scripts\python.exe backend\pipeline\01_prepare_data.py</code>
          <code>.venv\Scripts\python.exe backend\pipeline\02_train_models.py</code>
          <code>uvicorn app.main:app --port 8000</code>
          <code>npm run dev</code>
        </div>
        <p className="fine-print">
          Models are deterministic (seed 42). All metrics shown on this page are computed on held-out data at training time and stored
          in <code>backend/artifacts/*.json</code>; the API serves those artefacts directly.
        </p>
      </div>
    </div>
  );
}
