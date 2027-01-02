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
import { ChartCard, ChartTooltip, ErrorBlock, LoadingBlock, Pill } from "../components/ui";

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

      {elasticity && (
        <ChartCard
          title="Price elasticity by category"
          subtitle={`How unit demand responds to a 1% price change · longer bar = more price-sensitive`}
          right={<Pill tone="teal">Overall ε = {Number(elasticity.overall?.elasticity ?? 0).toFixed(2)}</Pill>}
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
        </ChartCard>
      )}
    </div>
  );
}
