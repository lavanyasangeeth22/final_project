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
import { useWorkspace } from "../workspace";
import type { Insights, Kpis, ModuleKey, Quality } from "../types";
import { gbp, gbpCompact, num, pct } from "../format";
import { ChartCard, ChartTooltip, ErrorBlock, InfoNote, LoadingBlock, Pill } from "../components/ui";

const fmtModel = (s: string) => s.replace(" (baseline)", "");

const CARD_META: { key: ModuleKey; title: string; icon: typeof TrendingUp; tone: string }[] = [
  { key: "forecast", title: "Demand Forecast", icon: TrendingUp, tone: "teal" },
  { key: "segments", title: "Segmentation", icon: Users, tone: "indigo" },
  { key: "churn_clv", title: "Churn & CLV", icon: UserMinus, tone: "rose" },
  { key: "elasticity", title: "Price Elasticity", icon: Tags, tone: "sky" },
];

function UnavailableModelCard({ moduleKey, title, icon: Icon, tone, reason }: { moduleKey: ModuleKey; title: string; icon: typeof TrendingUp; tone: string; reason: string }) {
  return (
    <article className="model-card model-card-off" data-module={moduleKey}>
      <div className="model-card-head">
        <span className={`model-icon ${tone}`}><Icon size={18} /></span>
        <div>
          <h3>{title}</h3>
          <span className="model-badge model-badge-off">Unavailable</span>
        </div>
      </div>
      <div className="model-big model-big-off">—</div>
      <p className="model-desc">{reason}</p>
      <p className="model-off-hint">
        This model wasn&apos;t trained for this workspace. Upload a dataset with the required fields or more history to unlock it.
      </p>
    </article>
  );
}

export default function InsightsPage() {
  const ws = useWorkspace();
  const { data, loading, error, reload } = useApi<Insights>("/api/insights");
  if (loading && !data) return <LoadingBlock label="Loading model documentation…" />;
  if (error) return <ErrorBlock message={error} onRetry={reload} />;
  if (!data) return null;

  const forecast = data.forecast;
  const segmentation = data.segmentation;
  const churn = data.churn;
  const clv = data.clv;
  const elasticity = data.elasticity;
  const unavailable = data.unavailable ?? {};
  const d = data.data;
  const q: Partial<Quality> = d?.quality ?? {};
  const kpis: Partial<Kpis> = d?.kpis ?? {};
  const detail = ws.detail;
  const counts = detail?.counts ?? {};
  const outcomeMonths = detail?.windows?.eff_outcome_months ?? detail?.config?.outcome_months ?? 12;
  const catMode = detail?.categories_mode ?? detail?.config?.category_mode ?? "auto";
  const catList = detail?.categories ?? [];
  const dateStart = kpis.date_start ?? detail?.source?.date_start ?? detail?.windows?.feature_start ?? "";
  const dateEnd = kpis.date_end ?? detail?.source?.date_end ?? detail?.windows?.outcome_end ?? detail?.windows?.feature_end ?? "";

  const churnRows = churn
    ? Object.entries(churn.comparison ?? {}).map(([name, m]) => ({ name: fmtModel(name), ...m, best: name === churn.best_model }))
    : [];
  const clvRows = clv
    ? Object.entries(clv.comparison ?? {}).map(([name, m]) => ({ name, ...m, best: name === clv.best_model }))
    : [];
  const fcRows = forecast
    ? Object.entries(forecast.comparison ?? {})
        .map(([name, m]) => ({ name, ...m }))
        .sort((a, b) => (a.wmape ?? 0) - (b.wmape ?? 0))
    : [];
  const bestFcWmape = fcRows[0]?.wmape ?? 0;
  const naiveFc = fcRows.find((r) => r.name.toLowerCase().startsWith("seasonal naive"));
  const fcGap = naiveFc ? (naiveFc.wmape ?? 0) - bestFcWmape : null;
  const seriesRows = forecast
    ? Object.entries(forecast.per_series_metrics ?? {})
        .map(([name, m]) => ({ name, ...m }))
        .sort((a, b) => a.wmape - b.wmape)
    : [];
  const maxSeriesWmape = Math.max(0.01, ...seriesRows.map((r) => r.wmape));
  const bestClf = churn ? churn.comparison?.[churn.best_model] ?? Object.values(churn.comparison ?? {})[0] : undefined;
  const bestClv = clv ? clv.comparison?.[clv.best_model] ?? Object.values(clv.comparison ?? {})[0] : undefined;
  const clvBaseline = clv ? Object.entries(clv.comparison ?? {}).find(([name]) => /baseline/i.test(name))?.[1] : undefined;
  const elSorted = elasticity ? [...(elasticity.by_category ?? [])].sort((a, b) => a.elasticity - b.elasticity) : [];
  const elHigh = elSorted.filter((c) => c.confidence === "high").length;
  const elMax = Math.max(1, ...elSorted.map((c) => Math.abs(c.elasticity)));
  const elChart = elSorted.map((c) => ({
    category: c.category,
    abs: Math.abs(c.elasticity),
    elasticity: c.elasticity,
  }));
  const seriesCount = Math.max(0, Object.keys(forecast?.per_series_metrics ?? {}).length - 1);
  const segK = segmentation?.silhouette_by_k ?? [];
  const segValues = segK.map((x) => x.silhouette);
  const segBest = segK.length ? segK.reduce((a, b) => (b.silhouette > a.silhouette ? b : a)) : null;
  const segDomain: [number, number] = segValues.length
    ? [
        Math.max(0, Math.floor((Math.min(...segValues) - 0.03) * 20) / 20),
        Math.min(1, Math.ceil((Math.max(...segValues) + 0.03) * 20) / 20),
      ]
    : [0, 1];
  const setup = churn?.modeling_setup;
  const missingCards = CARD_META.filter((c) => {
    if (c.key === "forecast") return !forecast;
    if (c.key === "segments") return !segmentation;
    if (c.key === "churn_clv") return !churn || !clv;
    return !elasticity;
  });
  const hasChurn = !!churn && !!bestClf;
  const hasClv = !!clv && !!bestClv;

  const catCount = catList.length || Number(counts.categories ?? 0) || 0;
  const catWord = catCount === 1 ? "category" : "categories";
  const catCountText = catCount > 0 ? `${num(catCount)} ${catWord}` : catWord;
  const catModeText =
    catMode === "mapped"
      ? `Mapped from your category column (${catCountText})`
      : catMode === "classifier" || catMode === "classifier_demo"
        ? `Inferred from product descriptions (${catCountText})`
        : `${catCountText} in this dataset`;

  return (
    <div className="page">
      <section className="model-grid">
        {forecast ? (
          <article className="model-card">
            <div className="model-card-head">
              <span className="model-icon teal"><TrendingUp size={18} /></span>
              <div>
                <h3>Demand Forecast</h3>
                <span className="model-badge">{fmtModel(forecast.best_model)}</span>
              </div>
            </div>
            <div className="model-big">{pct(forecast.total_metrics?.wmape ?? 0, 2)} <span>test WMAPE</span></div>
            <div className="model-rows">
              <div><span>Seasonal naive baseline</span><strong>{naiveFc ? pct(naiveFc.wmape ?? 0, 2) : "—"}</strong></div>
              <div><span>Holdout window</span><strong>{forecast.holdout?.weeks ?? 0} weeks</strong></div>
              <div><span>Forecast horizon</span><strong>{forecast.future_horizon_weeks} weeks</strong></div>
            </div>
            <p className="model-desc">
              Direct multi-horizon forecasting pooled across Total{seriesCount > 0 ? ` + ${seriesCount} ${seriesCount === 1 ? "category" : "categories"}` : ""},
              using lags, rolling statistics, week-of-year seasonality and same-week-last-year revenue. 80% prediction bands come from
              quantile models.
            </p>
          </article>
        ) : (
          <UnavailableModelCard moduleKey="forecast" title="Demand Forecast" icon={TrendingUp} tone="teal" reason={unavailable.forecast?.reason ?? "Not enough weekly history to train a forecast for this dataset."} />
        )}

        {segmentation ? (
          <article className="model-card">
            <div className="model-card-head">
              <span className="model-icon indigo"><Users size={18} /></span>
              <div>
                <h3>Segmentation</h3>
                <span className="model-badge">K-Means · k = {segmentation.k}</span>
              </div>
            </div>
            <div className="model-big">{Number(segmentation.silhouette ?? 0).toFixed(3)} <span>silhouette</span></div>
            <div className="model-rows">
              <div><span>Customers clustered</span><strong>{num(segmentation.total_customers)}</strong></div>
              <div><span>Segments</span><strong>{segmentation.segments?.length ?? segmentation.k}</strong></div>
              <div><span>Champions revenue share</span><strong>{pct(segmentation.segments?.find((s) => s.name === "Champions")?.revenue_share_pct ?? 0)}</strong></div>
            </div>
            <p className="model-desc">
              Standardised purchase frequency, monetary value and recency clustered with K-Means; RFM quintile scores (1–5) computed per
              customer to profile and name each segment.
            </p>
          </article>
        ) : (
          <UnavailableModelCard moduleKey="segments" title="Segmentation" icon={Users} tone="indigo" reason={unavailable.segments?.reason ?? "Customer segmentation needs a customer identifier and enough repeat customers."} />
        )}

        {churn || clv ? (
          <>
            {hasChurn && (
              <article className="model-card">
                <div className="model-card-head">
                  <span className="model-icon rose"><UserMinus size={18} /></span>
                  <div>
                    <h3>Churn Prediction</h3>
                    <span className="model-badge">{fmtModel(churn!.best_model)}</span>
                  </div>
                </div>
                <div className="model-big">{(bestClf?.roc_auc ?? 0).toFixed(3)} <span>holdout ROC-AUC</span></div>
                <div className="model-rows">
                  <div><span>PR-AUC</span><strong>{(bestClf?.pr_auc ?? 0).toFixed(3)}</strong></div>
                  <div><span>Brier score</span><strong>{(bestClf?.brier ?? 0).toFixed(3)}</strong></div>
                  <div><span>Recall @ top 20%</span><strong>{pct((bestClf?.recall_top20pct ?? 0) * 100, 1)}</strong></div>
                </div>
                <p className="model-desc">
                  Predicts the probability a customer makes no purchase in the next {outcomeMonths} months.
                  {setup?.features ? ` ${setup.features.length} behavioural features` : " Behavioural features"} observed before{" "}
                  {setup?.feature_window ?? "the feature window"}; labels from {setup?.label_window ?? `${outcomeMonths} months after the cutoff`};
                  stratified 80/20 holdout.
                </p>
              </article>
            )}
            {hasClv && (
              <article className="model-card">
                <div className="model-card-head">
                  <span className="model-icon amber"><Wallet size={18} /></span>
                  <div>
                    <h3>Customer Lifetime Value</h3>
                    <span className="model-badge">{clv!.best_model}</span>
                  </div>
                </div>
                <div className="model-big">{gbp(bestClv?.mae ?? 0, 0)} <span>holdout MAE</span></div>
                <div className="model-rows">
                  <div><span>Historic-spend baseline MAE</span><strong>{clvBaseline ? gbp(clvBaseline.mae, 0) : "—"}</strong></div>
                  <div><span>R²</span><strong>{bestClv?.r2 != null ? bestClv.r2.toFixed(3) : "—"}</strong></div>
                  <div><span>Portfolio predicted CLV</span><strong>{gbpCompact(clv!.total_predicted_clv ?? 0)}</strong></div>
                </div>
                <p className="model-desc">
                  Two-part model: P(active next {outcomeMonths} months) from the churn classifier × historic spend × growth ratio predicted by a
                  gradient-boosting model trained only on retained customers.
                </p>
              </article>
            )}
          </>
        ) : (
          <UnavailableModelCard moduleKey="churn_clv" title="Churn & CLV" icon={UserMinus} tone="rose" reason={unavailable.churn_clv?.reason ?? "Churn and CLV models need identifiable customers with enough repeat purchases and a long enough history."} />
        )}

        {elasticity ? (
          <article className="model-card">
            <div className="model-card-head">
              <span className="model-icon sky"><Tags size={18} /></span>
              <div>
                <h3>Price Elasticity</h3>
                <span className="model-badge">Item fixed effects</span>
              </div>
            </div>
            <div className="model-big">{Number(elasticity.overall?.elasticity ?? 0).toFixed(2)} <span>overall elasticity</span></div>
            <div className="model-rows">
              <div><span>Items with price variation</span><strong>{num(elasticity.overall?.n_items ?? 0)}</strong></div>
              <div><span>Item-weeks observed</span><strong>{num(elasticity.overall?.n_obs ?? 0)}</strong></div>
              <div><span>t-statistic</span><strong>{elasticity.overall?.t_stat != null ? elasticity.overall.t_stat.toFixed(1) : "—"}</strong></div>
            </div>
            <p className="model-desc">
              Within-item log-log regression: log(weekly units) ~ log(average price), identified purely from price changes of the
              <em> same product</em> over time. {elHigh} of {elSorted.length} category estimate{elSorted.length === 1 ? " is" : "s are"} high-confidence.
            </p>
          </article>
        ) : (
          <UnavailableModelCard moduleKey="elasticity" title="Price Elasticity" icon={Tags} tone="sky" reason={unavailable.elasticity?.reason ?? "Price elasticity needs multiple weeks of price variation within products."} />
        )}
      </section>

      {missingCards.length > 0 && (
        <div className="insights-missing-note">
          <strong>{missingCards.length} model{missingCards.length === 1 ? " is" : "s are"} unavailable for this workspace.</strong>{" "}
          Sections that depend on {missingCards.length === 1 ? "it are" : "them are"} hidden below. Upload more complete data — or switch
          back to the demo workspace — to see the full model documentation.
        </div>
      )}

      {(forecast || segmentation) && (
        <section className="grid grid-2">
          {forecast && (
            <ChartCard
              title="Forecast backtest — model comparison"
              subtitle={`Total weekly revenue · last ${forecast.holdout?.weeks ?? 0} weeks held out · lower WMAPE is better`}
            >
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
                {naiveFc ? (
                  <>
                    The selected model ({fmtModel(forecast.best_model)}) scores {pct(bestFcWmape, 2)} WMAPE versus{" "}
                    {pct(naiveFc.wmape ?? 0, 2)} for the Seasonal Naive baseline —{" "}
                    {fcGap != null && fcGap >= 0
                      ? `${pct(Math.abs(fcGap), 2)} points ${fcGap > 0.005 ? "better" : "different"}`
                      : `${pct(Math.abs(fcGap ?? 0), 2)} points worse`}
                    . Every candidate is trained on the same history up to <strong>{forecast.holdout?.origin_week}</strong> and scored on the
                    following {forecast.holdout?.weeks ?? 0} weeks.
                  </>
                ) : (
                  <>
                    Every candidate is trained on the same history up to <strong>{forecast.holdout?.origin_week}</strong> and scored on the
                    following {forecast.holdout?.weeks ?? 0} weeks.
                  </>
                )}
              </InfoNote>
            </ChartCard>
          )}

          {forecast && (
            <ChartCard title="Forecast accuracy by series" subtitle="Backtest WMAPE of the selected model per series">
              {seriesRows.length === 0 ? (
                <p className="muted">No per-series accuracy is available.</p>
              ) : (
                <div className="hbars-compact">
                  {seriesRows.map((r) => (
                    <div className="hbar-row" key={r.name}>
                      <span className="hbar-label">{r.name}</span>
                      <div className="hbar-track">
                        <div
                          className="hbar-fill"
                          style={{
                            width: `${Math.max(3, (r.wmape / maxSeriesWmape) * 100)}%`,
                            background:
                              r.name === "Total"
                                ? "linear-gradient(90deg,#3B9181,#3B82F6)"
                                : r.wmape <= 25
                                  ? "rgba(71,52,246,0.8)"
                                  : "rgba(248,175,28,0.8)",
                          }}
                        />
                      </div>
                      <span className="hbar-val">{pct(r.wmape, 1)}</span>
                    </div>
                  ))}
                </div>
              )}
              <p className="fine-print">
                Total revenue backtest error is {pct(bestFcWmape, 2)}; smaller or lumpier series are inherently harder to forecast at weekly
                granularity.
              </p>
            </ChartCard>
          )}

          {segmentation && (
            <ChartCard title="Segment composition" subtitle="Customers, spend and value concentration by segment">
              {(segmentation.segments ?? []).length === 0 ? (
                <p className="muted">No segments were produced.</p>
              ) : (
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
              )}
            </ChartCard>
          )}
        </section>
      )}

      {segmentation && (
        <section className="grid grid-1-2">
          <ChartCard title="Segmentation quality by k" subtitle="Silhouette score across candidate cluster counts">
            {segK.length === 0 ? (
              <p className="muted">No cluster comparison was recorded.</p>
            ) : (
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={segK} margin={{ top: 10, right: 8, left: -16, bottom: 0 }}>
                  <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
                  <XAxis dataKey="k" tick={{ fill: "#8A90A0", fontSize: 12 }} axisLine={false} tickLine={false} tickFormatter={(v) => `k=${v}`} />
                  <YAxis domain={segDomain} tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} />
                  <Tooltip content={<ChartTooltip formatter={(v: number) => v.toFixed(3)} />} cursor={{ fill: "rgba(71,52,246,0.05)" }} />
                  <Bar dataKey="silhouette" name="Silhouette" radius={[6, 6, 0, 0]} maxBarSize={46}>
                    {segK.map((d) => (
                      <Cell key={d.k} fill={d.k === segmentation.k ? "#3B9181" : "rgba(71,52,246,0.55)"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            )}
            <p className="fine-print">
              {segBest
                ? segBest.k === segmentation.k
                  ? `k=${segmentation.k} maximises silhouette (${Number(segBest.silhouette).toFixed(3)}) and is the cluster count used for this workspace.`
                  : `k=${segBest.k} maximises silhouette (${Number(segBest.silhouette).toFixed(3)}); k=${segmentation.k} (silhouette ${Number(segmentation.silhouette).toFixed(3)}) is the largest k within 0.05 of the maximum, chosen so each segment maps to a distinct marketing action.`
                : `k=${segmentation.k} is the cluster count used for this workspace (silhouette ${Number(segmentation.silhouette).toFixed(3)}).`}
            </p>
          </ChartCard>

          <ChartCard title="Method & assumptions" subtitle="How segmentation is fitted for this workspace">
            <ul className="bullet-list">
              <li><strong>Method:</strong> {segmentation.method ?? "K-Means on standardised RFM features"}.</li>
              <li><strong>Features:</strong> {(segmentation.features ?? []).join(", ") || "RFM features"}.</li>
              <li><strong>Snapshot date:</strong> {segmentation.snapshot_date}. Segments describe observed purchase behaviour up to this date.</li>
            </ul>
            <InfoNote>
              Segments are descriptive, not causal — use them to prioritise campaigns, then validate with controlled tests.
            </InfoNote>
          </ChartCard>
        </section>
      )}

      {(hasChurn || hasClv) && (
        <section className="grid grid-2">
          {hasChurn && churn && (
            <ChartCard
              title="Churn classifier — holdout metrics"
              subtitle={`20% stratified holdout (n = ${num(setup?.test_customers ?? 0)}) · positive class = no purchase in next ${outcomeMonths} months`}
            >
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
                        <td className="num strong">{(r.roc_auc ?? 0).toFixed(4)}</td>
                        <td className="num">{(r.pr_auc ?? 0).toFixed(4)}</td>
                        <td className="num">{(r.brier ?? 0).toFixed(4)}</td>
                        <td className="num">{pct((r.recall_top20pct ?? 0) * 100, 1)}</td>
                        <td className="num">{pct((r.accuracy ?? 0) * 100, 1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <InfoNote>
                Design: features come from <strong>{setup?.feature_window ?? "history before the cutoff"}</strong>; outcomes are measured in{" "}
                <strong>{setup?.label_window ?? `the ${outcomeMonths} months after the cutoff`}</strong>. No future information leaks into the
                features — the cutoff design mirrors how the model is deployed (predict the next {outcomeMonths} months from history up to today).
              </InfoNote>
            </ChartCard>
          )}

          {hasClv && clv && (
            <ChartCard
              title="CLV regressor — holdout metrics"
              subtitle={`80/20 split of customers active before the cutoff (n = ${num(setup?.test_customers ?? 0)})`}
            >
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
                        <td className="num strong">{gbp(r.mae ?? 0, 0)}</td>
                        <td className="num">{gbp(r.rmse ?? 0, 0)}</td>
                        <td className="num">{r.r2 != null ? r.r2.toFixed(3) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {(setup?.features ?? []).length > 0 && (
                <div className="feature-list">
                  <div className="feature-list-title">Model inputs ({setup!.features.length})</div>
                  <div className="tag-cloud">
                    {setup!.features.map((f) => (
                      <span className="tag" key={f}>{f}</span>
                    ))}
                  </div>
                </div>
              )}
            </ChartCard>
          )}
        </section>
      )}

      {(churn || clv) && (
        <section className="grid grid-2">
          {churn && churn.feature_importance?.length > 0 && (
            <ChartCard title="Churn feature importance" subtitle="Share of model importance (%)">
              <div className="imp-list">
                {churn.feature_importance.map((f, i) => (
                  <div className="imp-row" key={f.feature}>
                    <span className="imp-rank">{i + 1}</span>
                    <span className="imp-name">{f.feature}</span>
                    <div className="imp-track">
                      <div className="imp-fill" style={{ width: `${(f.importance_pct / Math.max(0.01, churn.feature_importance[0].importance_pct)) * 100}%`, background: "linear-gradient(90deg,#F43F5E,#F8AF1C)" }} />
                    </div>
                    <span className="imp-val">{pct(f.importance_pct, 1)}</span>
                  </div>
                ))}
              </div>
            </ChartCard>
          )}
          {clv && clv.feature_importance?.length > 0 && (
            <ChartCard title="CLV feature importance" subtitle="Share of gain in the growth-ratio model (%)">
              <div className="imp-list">
                {clv.feature_importance.map((f, i) => (
                  <div className="imp-row" key={f.feature}>
                    <span className="imp-rank">{i + 1}</span>
                    <span className="imp-name">{f.feature}</span>
                    <div className="imp-track">
                      <div className="imp-fill" style={{ width: `${(f.importance_pct / Math.max(0.01, clv.feature_importance[0].importance_pct)) * 100}%`, background: "linear-gradient(90deg,#3B9181,#3B82F6)" }} />
                    </div>
                    <span className="imp-val">{pct(f.importance_pct, 1)}</span>
                  </div>
                ))}
              </div>
            </ChartCard>
          )}
        </section>
      )}

      {elasticity && (
        <ChartCard
          title="Price elasticity by category"
          subtitle={`Within-item fixed-effects estimate of how unit demand responds to a 1% price change · longer bar = more price-sensitive · ${elHigh} of ${elSorted.length} categories are high-confidence`}
          right={<Pill tone="teal">Overall ε = {Number(elasticity.overall?.elasticity ?? 0).toFixed(2)}{elasticity.overall?.se != null ? ` · SE ${elasticity.overall.se.toFixed(3)}` : ""}</Pill>}
        >
          {elSorted.length === 0 ? (
            <p className="muted">No category-level elasticity estimates are available for this dataset.</p>
          ) : (
            <div className="grid grid-1-1">
              <ResponsiveContainer width="100%" height={Math.max(220, elSorted.length * 30)}>
                <BarChart data={elChart} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 0 }}>
                  <CartesianGrid stroke="rgba(22,18,16,0.07)" horizontal={false} />
                  <XAxis
                    type="number"
                    domain={[0, Math.max(1, Math.ceil(elMax * 1.15 * 2) / 2)]}
                    tickFormatter={(v: number) => v.toFixed(1)}
                    tick={{ fill: "#8A90A0", fontSize: 11 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis type="category" dataKey="category" width={134} tick={{ fill: "#646A78", fontSize: 11 }} axisLine={false} tickLine={false} />
                  <Tooltip
                    content={
                      <ChartTooltip
                        labelFormatter={(name: string) => name}
                        formatter={(_v: number, p: any) => `ε = ${p?.payload?.elasticity?.toFixed(3)}`}
                      />
                    }
                    cursor={{ fill: "rgba(71,52,246,0.05)" }}
                  />
                  <Bar dataKey="abs" name="Price elasticity" radius={[0, 6, 6, 0]} maxBarSize={18}>
                    {elChart.map((c, i) => (
                      <Cell key={c.category} fill={i % 2 === 0 ? "#3B9181" : "#3B82F6"} />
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
                        <td className="num">{c.t_stat != null ? c.t_stat.toFixed(1) : "—"}</td>
                        <td className="num">{num(c.n_items)}</td>
                        <td className="num">{num(c.n_obs)}</td>
                        <td><Pill tone={c.confidence === "high" ? "good" : c.confidence === "medium" ? "warn" : "neutral"}>{c.confidence}</Pill></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          <InfoNote>
            <strong>Method:</strong> {elasticity.method}. Each item&apos;s weekly units are regressed on its average selling price after
            removing item means, so stable differences between products (e.g. expensive vs cheap lines) cannot bias the estimate.
            Elasticities are clipped to [−4, −0.5] for the simulator. <strong>Assumption:</strong> constant elasticity within each
            category; cross-category and competitor effects are ignored.
          </InfoNote>
        </ChartCard>
      )}

      <section className="grid grid-2">
        <ChartCard title="Data pipeline & quality" subtitle="Source rows → cleaned transaction table → analytics tables">
          <div className="funnel-list">
            <div className="funnel-row"><span>Raw rows</span><strong>{num(q.rows_raw ?? detail?.source?.rows_raw ?? 0)}</strong></div>
            <div className="funnel-row minus"><span>Exact duplicates removed</span><strong>−{num(q.duplicates_removed ?? 0)}</strong></div>
            <div className="funnel-row minus"><span>Cancellations / returns removed</span><strong>−{num(q.cancelled_removed ?? 0)}</strong></div>
            <div className="funnel-row minus"><span>Invalid dates removed</span><strong>−{num(q.invalid_date_removed ?? 0)}</strong></div>
            <div className="funnel-row minus"><span>Non-product lines (postage, fees, adjustments)</span><strong>−{num(q.non_product_removed ?? 0)}</strong></div>
            <div className="funnel-row minus"><span>Non-positive quantity</span><strong>−{num(q.nonpositive_qty_removed ?? 0)}</strong></div>
            <div className="funnel-row minus"><span>Non-positive price</span><strong>−{num(q.nonpositive_price_removed ?? 0)}</strong></div>
            <div className="funnel-row plus"><span>Clean transaction lines</span><strong>{num(q.rows_clean ?? 0)}</strong></div>
          </div>
          <div className="data-notes">
            <div>
              <Database size={14} /> <strong>Period:</strong>{" "}
              {dateStart && dateEnd ? `${dateStart} → ${dateEnd}` : "Date range not recorded"}
              {kpis.total_orders != null ? ` · ${num(kpis.total_orders)} orders` : ""}
              {kpis.total_customers != null ? ` · ${num(kpis.total_customers)} identified customers` : ""}
            </div>
            <div><Tags size={14} /> <strong>Categories:</strong> {catModeText}</div>
            <div>
              <Users size={14} /> <strong>Missing customer IDs:</strong> {num(q.missing_customer_rows_clean ?? 0)} clean lines
              ({pct(q.missing_customer_revenue_share_pct ?? 0)} of revenue) kept in revenue KPIs, excluded from customer models
            </div>
            <div>
              <Activity size={14} /> <strong>Weeks:</strong>{" "}
              {counts.weeks_count != null
                ? `${num(counts.weeks_count)} weeks in the weekly grid${counts.weeks_with_revenue != null ? ` · ${num(counts.weeks_with_revenue)} with revenue` : ""}`
                : "Weekly date coverage depends on the mapped invoice dates"}
            </div>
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
              <div><strong>Category labels depend on your mapping.</strong>{" "}
                {catMode === "mapped"
                  ? "Categories come from the category column you mapped during upload; model results are only as consistent as those labels."
                  : "When no category column is mapped, product families are inferred from description keywords and unclassified lines fall into \"Other\"."}</div>
            </li>
            <li>
              <BrainCircuit size={15} />
              <div><strong>Single-business snapshot.</strong>{" "}
                {dateStart && dateEnd ? `This workspace covers ${dateStart} to ${dateEnd}.` : "This workspace covers one business over one period."}{" "}
                Seasonality and elasticities may not transfer to other retailers or periods.</div>
            </li>
            <li>
              <Wallet size={15} />
              <div><strong>Churn is behavioural, not contractual.</strong> &quot;Churn&quot; = no purchase in the next {outcomeMonths} months;
              some customers are simply infrequent buyers. CLV estimates are point projections with heavy-tailed errors — use ranges for
              decisions.</div>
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
          <code>prepare: clean &amp; validate mapped rows → analytics tables</code>
          <code>train: forecast · segments · churn · CLV · elasticity</code>
          <code>serve: active workspace version → /api/*</code>
        </div>
        <p className="fine-print">
          Every workspace runs the same parameterised pipeline in a background job, and all metrics on this page are computed on
          held-out data at training time and stored with the active version of the workspace (&quot;{detail?.active_version ?? "v1"}&quot;).
          Change training settings in Data settings and rerun to recompute them. Models are deterministic (seed 42).
        </p>
      </div>
    </div>
  );
}
