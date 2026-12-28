import { useEffect, useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Calculator,
  Download,
  Megaphone,
  RotateCcw,
  SlidersHorizontal,
  Sparkles,
  Tags,
  Target,
  TrendingDown,
  TrendingUp,
  Users,
} from "lucide-react";
import { downloadFile, useApi, usePost } from "../api";
import { useModule, useWorkspace } from "../workspace";
import type { Elasticity, PricingResult, TargetingResult } from "../types";
import { axisMoney, gbp, gbpCompact, gbpSigned, num, pct, segmentColor, signedPct } from "../format";
import {
  ChartCard,
  ChartTooltip,
  DownloadButton,
  ErrorBlock,
  InfoNote,
  LoadingBlock,
  ModuleUnavailableCard,
  Pill,
  StatCard,
} from "../components/ui";

type Tab = "pricing" | "targeting";

export default function SimulatorPage() {
  const elasticity = useModule("elasticity");
  const targeting = useModule("targeting");
  const [tab, setTab] = useState<Tab>(() => (elasticity.available ? "pricing" : "targeting"));

  /* When the workspace changes, move off a tab that is no longer available.
     Depend only on availability so a user can still open an unavailable tab to
     read why it is disabled. */
  useEffect(() => {
    if (!elasticity.available && targeting.available) setTab("targeting");
    else if (!targeting.available && elasticity.available) setTab("pricing");
  }, [elasticity.available, targeting.available]);

  const tabAvailable = tab === "pricing" ? elasticity.available : targeting.available;

  return (
    <div className="page">
      <div className="tabs" role="tablist" aria-label="Simulator type">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "pricing"}
          className={`tab ${tab === "pricing" ? "active" : ""} ${elasticity.available ? "" : "tab-off"}`}
          onClick={() => setTab("pricing")}
          title={elasticity.available ? undefined : elasticity.reason}
        >
          <Tags size={16} /> Pricing &amp; Promo Simulator
          {!elasticity.available && <span className="tab-off-tag">unavailable</span>}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "targeting"}
          className={`tab ${tab === "targeting" ? "active" : ""} ${targeting.available ? "" : "tab-off"}`}
          onClick={() => setTab("targeting")}
          title={targeting.available ? undefined : targeting.reason}
        >
          <Target size={16} /> Campaign Targeting Simulator
          {!targeting.available && <span className="tab-off-tag">unavailable</span>}
        </button>
      </div>
      {!tabAvailable ? (
        <ModuleUnavailableCard moduleKey={tab === "pricing" ? "elasticity" : "targeting"} />
      ) : tab === "pricing" ? (
        <PricingTab />
      ) : (
        <TargetingTab />
      )}
    </div>
  );
}

/* ========================================================================== */
/* PRICING                                                                    */
/* ========================================================================== */
function PricingTab() {
  const ws = useWorkspace();
  const cfg = ws.detail?.config;
  const defaultMargin = Math.min(95, Math.max(1, Math.round(cfg?.default_margin_pct ?? 35)));
  const defaultWeeks = Math.min(52, Math.max(1, Math.round(cfg?.default_horizon_weeks ?? 4)));
  const el = useApi<Elasticity>("/api/elasticity");
  const [prices, setPrices] = useState<Record<string, number>>({});
  const [margin, setMargin] = useState(defaultMargin);
  const [weeks, setWeeks] = useState(defaultWeeks);
  const sim = usePost<{ discounts: Record<string, number>; margin_pct: number; horizon_weeks: number }, PricingResult>(
    "/api/simulate/pricing",
  );

  useEffect(() => {
    if (el.data && Object.keys(prices).length === 0) {
      const init: Record<string, number> = {};
      el.data.by_category.forEach((c) => (init[c.category] = 0));
      setPrices(init);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [el.data]);

  const ready = !!el.data && Object.keys(prices).length > 0;
  const runSim = sim.run;
  useEffect(() => {
    if (!ready) return;
    runSim({ discounts: prices, margin_pct: margin, horizon_weeks: weeks });
  }, [ready, prices, margin, weeks, runSim]);

  const res = sim.data;
  const baseWeekly = el.data?.base_weekly_revenue_last4w?.Total ?? 0;
  const cats = useMemo(
    () =>
      el.data
        ? [...el.data.by_category].sort(
            (a, b) =>
              (el.data!.base_weekly_revenue_last4w[b.category] ?? 0) -
              (el.data!.base_weekly_revenue_last4w[a.category] ?? 0),
          )
        : [],
    [el.data],
  );

  const setAll = (v: number) => {
    if (!el.data) return;
    const next: Record<string, number> = {};
    el.data.by_category.forEach((c) => (next[c.category] = v));
    setPrices(next);
  };

  const reset = () => {
    setAll(0);
    setMargin(defaultMargin);
    setWeeks(defaultWeeks);
  };

  const applyOptimizer = () => {
    if (!res) return;
    const next: Record<string, number> = {};
    res.optimal.per_category.forEach((r) => {
      next[r.category] = -r.recommended_price_change_pct;
    });
    setPrices(next);
  };

  const exportScenario = () =>
    downloadFile(`/api/workspaces/${encodeURIComponent(ws.activeId)}/exports/scenario`, {
      workspace: null,
      method: "POST",
      body: {
        type: "pricing",
        inputs: { discounts: prices, margin_pct: margin, horizon_weeks: weeks },
      },
      fallbackName: "pricing-scenario.csv",
    });

  if (el.loading && !el.data) return <LoadingBlock label="Loading elasticity estimates…" />;
  if (el.error) return <ErrorBlock message={el.error} onRetry={el.reload} />;

  return (
    <div className="page">
      <div className="sim-layout">
        <div className="sim-panel">
          <div className="card">
            <div className="card-head">
              <div>
                <h3 className="card-title">Price policy</h3>
                <p className="card-sub">Set margin assumptions and price moves per category</p>
              </div>
              <button className="btn btn-ghost btn-sm" onClick={reset}>
                <RotateCcw size={13} /> Reset
              </button>
            </div>
            <div className="card-body">
              <div className="control-row">
                <div className="control-label">
                  <span>Gross margin on base price</span>
                  <strong>{margin}%</strong>
                </div>
                <input type="range" min={1} max={95} step={1} value={margin} onChange={(e) => setMargin(Number(e.target.value))} aria-label="Gross margin on base price (%)" />
              </div>
              <div className="control-row">
                <span className="control-label">
                  <span>Simulation horizon</span>
                  <strong>{weeks} week{weeks > 1 ? "s" : ""}</strong>
                </span>
                <input type="range" min={1} max={52} step={1} value={weeks} onChange={(e) => setWeeks(Number(e.target.value))} aria-label="Simulation horizon in weeks" />
              </div>
              <div className="preset-row">
                <button className="btn btn-sm" onClick={() => setAll(0)}>No change</button>
                <button className="btn btn-sm" onClick={() => setAll(10)}>10% off all</button>
                <button className="btn btn-sm" onClick={() => setAll(20)}>20% off all</button>
                <button className="btn btn-sm btn-accent" onClick={applyOptimizer} disabled={!res}>
                  <Sparkles size={13} /> Apply optimizer prices
                </button>
              </div>
              <p className="fine-print">
                Base weekly revenue in the last 4 historical weeks: <strong>{gbp(baseWeekly)}</strong>. Margin is applied to the base
                price, so unit cost = (1 − margin). Drag left for a price increase (max +25%) or right for a discount (max 50%); the
                optimizer may recommend either. Default margin and horizon come from this workspace&apos;s settings.
              </p>
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <div>
                <h3 className="card-title">Prices by category</h3>
                <p className="card-sub">Drag right = discount · drag left = price increase</p>
              </div>
            </div>
            <div className="card-body price-list">
              {cats.length === 0 && <p className="muted">No categories with price variation were estimated for this dataset.</p>}
              {cats.map((c) => {
                const v = prices[c.category] ?? 0;
                const base = el.data!.base_weekly_revenue_last4w[c.category] ?? 0;
                return (
                  <div className="price-row" key={c.category}>
                    <div className="price-row-head">
                      <span className="price-name">{c.category}</span>
                      <span className="price-elas">ε {c.elasticity.toFixed(2)}</span>
                      <span className={`price-badge ${v > 0 ? "disc" : v < 0 ? "inc" : ""}`}>
                        {v === 0 ? "No change" : v > 0 ? `Discount ${v}%` : `Price +${-v}%`}
                      </span>
                    </div>
                    <input
                      type="range"
                      min={-25}
                      max={50}
                      step={1}
                      value={v}
                      onChange={(e) => setPrices((p) => ({ ...p, [c.category]: Number(e.target.value) }))}
                      aria-label={`Price change for ${c.category}`}
                    />
                    <div className="price-row-meta">
                      <span>{gbpCompact(base)} / week</span>
                      <span className="muted">{c.confidence} confidence · {c.n_items} items</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        <div className="sim-results">
          {sim.error && <ErrorBlock message={sim.error} onRetry={() => runSim({ discounts: prices, margin_pct: margin, horizon_weeks: weeks })} />}
          {!res && !sim.error && <LoadingBlock label="Running simulation…" />}
          {res && (
            <>
              <div className="result-toolbar">
                <span className="muted">
                  Simulated next {weeks} week{weeks > 1 ? "s" : ""} · {margin}% base margin
                </span>
                <DownloadButton
                  label="Export scenario CSV"
                  icon={<Download size={14} />}
                  title="Download the current pricing scenario and its per-category results"
                  onDownload={exportScenario}
                />
              </div>
              <div className={`result-grid ${sim.loading ? "dim" : ""}`}>
                <StatCard
                  label={`Revenue · next ${weeks} week${weeks > 1 ? "s" : ""}`}
                  value={gbpCompact(res.total.new_revenue)}
                  icon={res.total.revenue_delta >= 0 ? <TrendingUp size={18} /> : <TrendingDown size={18} />}
                  accent="indigo"
                  delta={signedPct(res.total.revenue_delta_pct, 2)}
                  deltaTone={res.total.revenue_delta >= 0 ? "up" : "down"}
                  sub={`${gbpSigned(res.total.revenue_delta)} vs ${gbpCompact(res.total.base_revenue)} baseline`}
                />
                <StatCard
                  label="Gross profit"
                  value={gbpCompact(res.total.new_profit)}
                  icon={res.total.profit_delta >= 0 ? <TrendingUp size={18} /> : <TrendingDown size={18} />}
                  accent={res.total.profit_delta >= 0 ? "teal" : "rose"}
                  delta={signedPct(res.total.profit_delta_pct, 2)}
                  deltaTone={res.total.profit_delta >= 0 ? "up" : "down"}
                  sub={`${gbpSigned(res.total.profit_delta)} vs ${gbpCompact(res.total.base_profit)} baseline`}
                />
                <StatCard
                  label="Unit volume"
                  value={signedPct(res.total.units_delta_pct, 1)}
                  icon={<Users size={18} />}
                  accent="amber"
                  sub="Aggregate change in units sold across all categories"
                />
                <StatCard
                  label="Blended margin after price moves"
                  value={pct((res.total.new_profit / Math.max(res.total.new_revenue, 1)) * 100, 1)}
                  icon={<Calculator size={18} />}
                  accent="violet"
                  sub={`Baseline margin ${margin}% · profit / revenue`}
                />
              </div>

              <ChartCard
                title="Uniform discount sweep"
                subtitle={
                  margin >= 56
                    ? `What if every category were discounted equally? At a ${margin}% margin, moderate discounts can grow profit — look for where the teal profit curve peaks while revenue (amber) keeps rising.`
                    : `What if every category were discounted equally? Elastic demand lifts revenue (amber), but at a ${margin}% margin every extra point of discount erodes profit (teal) — discounts cost more margin than they add volume.`
                }
              >
                <ResponsiveContainer width="100%" height={230}>
                  <LineChart data={res.uniform_curve} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
                    <XAxis dataKey="discount_pct" tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v) => `${v}%`} />
                    <YAxis tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v) => `${v > 0 ? "+" : ""}${v}%`} width={48} />
                    <Tooltip
                      content={<ChartTooltip labelFormatter={(v: number) => `${v}% discount`} formatter={(v: number) => signedPct(v, 2)} />}
                      cursor={{ stroke: "rgba(148,163,184,0.3)", strokeDasharray: "4 4" }}
                    />
                    <ReferenceLine y={0} stroke="rgba(148,163,184,0.4)" />
                    <Line type="monotone" dataKey="revenue_delta_pct" name="Revenue change" stroke="#F8AF1C" strokeWidth={2.4} dot={{ r: 3 }} />
                    <Line type="monotone" dataKey="profit_delta_pct" name="Profit change" stroke="#3B9181" strokeWidth={2.6} dot={{ r: 3 }} />
                  </LineChart>
                </ResponsiveContainer>
              </ChartCard>

              <ChartCard
                title="Category breakdown"
                subtitle={`Simulated next ${weeks} week${weeks > 1 ? "s" : ""} at ${margin}% base margin · sorted by baseline revenue`}
              >
                <div className="table-wrap">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Category</th>
                        <th className="num">Elasticity</th>
                        <th className="num">Price move</th>
                        <th className="num">Units Δ</th>
                        <th className="num">Revenue</th>
                        <th className="num">Revenue Δ</th>
                        <th className="num">Profit</th>
                        <th className="num">Profit Δ</th>
                      </tr>
                    </thead>
                    <tbody>
                      {res.by_category.map((r) => (
                        <tr key={r.category}>
                          <td className="strong">{r.category}</td>
                          <td className="num muted">{r.elasticity.toFixed(2)}</td>
                          <td className="num">
                            {r.discount_pct > 0 ? (
                              <Pill tone="warn">−{r.discount_pct}%</Pill>
                            ) : r.discount_pct < 0 ? (
                              <Pill tone="good">+{Math.abs(r.discount_pct)}%</Pill>
                            ) : (
                              <span className="muted">0%</span>
                            )}
                          </td>
                          <td className="num">{signedPct(r.units_delta_pct, 1)}</td>
                          <td className="num">{gbpCompact(r.new_revenue)}</td>
                          <td className={`num ${r.revenue_delta >= 0 ? "pos" : "neg"}`}>{signedPct(r.revenue_delta_pct, 1)}</td>
                          <td className="num strong">{gbpCompact(r.new_profit)}</td>
                          <td className={`num ${r.profit_delta >= 0 ? "pos" : "neg"}`}>{signedPct(r.profit_delta_pct, 1)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </ChartCard>

              <ChartCard
                title="Optimizer recommendation"
                subtitle={`Profit-maximising price move per category · search ${res.optimal.search_range}`}
                right={
                  <Pill tone={res.optimal.profit_uplift >= 0 ? "good" : "bad"}>
                    {signedPct(res.optimal.profit_uplift_pct, 1)} profit · {gbpSigned(res.optimal.profit_uplift)}
                  </Pill>
                }
              >
                <div className="optimizer-summary">
                  <div>
                    <span>Baseline profit</span>
                    <strong>{gbp(res.optimal.base_total_profit)}</strong>
                  </div>
                  <div className="opt-arrow">→</div>
                  <div>
                    <span>Profit at recommended prices</span>
                    <strong className="pos">{gbp(res.optimal.optimal_total_profit)}</strong>
                  </div>
                  <button className="btn btn-accent btn-sm" onClick={applyOptimizer}>
                    <Sparkles size={13} /> Apply to sliders
                  </button>
                </div>
                <div className="opt-grid">
                  {res.optimal.per_category.map((r) => (
                    <div className="opt-card" key={r.category}>
                      <div className="opt-card-head">
                        <strong>{r.category}</strong>
                        <span className={`opt-action ${r.action === "raise price" ? "up" : r.action === "discount" ? "down" : ""}`}>
                          {r.action === "raise price" ? `Price +${r.recommended_price_change_pct}%` : r.action === "discount" ? `Discount ${Math.abs(r.recommended_price_change_pct)}%` : "Hold price"}
                        </span>
                      </div>
                      <div className="opt-card-metrics">
                        <div><span>Profit</span><strong className="pos">{signedPct(r.profit_delta_pct, 1)}</strong></div>
                        <div><span>Revenue</span><strong className={r.revenue_delta_pct >= 0 ? "pos" : "neg"}>{signedPct(r.revenue_delta_pct, 1)}</strong></div>
                        <div><span>Units</span><strong className={r.units_delta_pct >= 0 ? "pos" : "neg"}>{signedPct(r.units_delta_pct, 1)}</strong></div>
                      </div>
                    </div>
                  ))}
                </div>
                <InfoNote>{res.note}</InfoNote>
              </ChartCard>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

/* ========================================================================== */
/* TARGETING                                                                  */
/* ========================================================================== */
const BANDS = ["Low", "Medium", "High", "Critical"];
const BAND_COLORS: Record<string, string> = { Low: "#2FB574", Medium: "#3B82F6", High: "#F8AF1C", Critical: "#F43F5E" };

function TargetingTab() {
  const ws = useWorkspace();
  const cfg = ws.detail?.config;
  const defaultMargin = Math.min(95, Math.max(1, Math.round(cfg?.default_margin_pct ?? 35)));
  const filters = useApi<{ segments: string[]; risk_bands: string[]; total: number }>("/api/customers/filters");
  const [segments, setSegments] = useState<string[]>([]);
  const [bands, setBands] = useState<string[]>([]);
  const [minChurn, setMinChurn] = useState(0.5);
  const [maxCustomers, setMaxCustomers] = useState("");
  const [lift, setLift] = useState(15);
  const [offer, setOffer] = useState(10);
  const [contact, setContact] = useState(0.75);
  const [margin, setMargin] = useState(defaultMargin);
  const sim = usePost<any, TargetingResult>("/api/simulate/targeting");

  const runSim = sim.run;
  useEffect(() => {
    if (!filters.data) return;
    const cap = maxCustomers.trim() === "" ? null : Math.max(1, Number(maxCustomers) || 1);
    runSim({
      segments,
      risk_bands: bands,
      min_churn: minChurn,
      max_customers: cap,
      retention_lift_pct: lift,
      offer_discount_pct: offer,
      contact_cost: contact,
      margin_pct: margin,
    });
  }, [filters.data, segments, bands, minChurn, maxCustomers, lift, offer, contact, margin, runSim]);

  const toggle = (arr: string[], setArr: (v: string[]) => void, v: string) =>
    setArr(arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);

  const res = sim.data;
  const bandOptions = filters.data?.risk_bands?.length ? filters.data.risk_bands : BANDS;
  const reset = () => {
    setSegments([]);
    setBands([]);
    setMinChurn(0.5);
    setMaxCustomers("");
    setLift(15);
    setOffer(10);
    setContact(0.75);
    setMargin(defaultMargin);
  };

  const exportScenario = () => {
    const cap = maxCustomers.trim() === "" ? null : Math.max(1, Number(maxCustomers) || 1);
    return downloadFile(`/api/workspaces/${encodeURIComponent(ws.activeId)}/exports/scenario`, {
      workspace: null,
      method: "POST",
      body: {
        type: "targeting",
        inputs: {
          segments,
          risk_bands: bands,
          min_churn: minChurn,
          max_customers: cap,
          retention_lift_pct: lift,
          offer_discount_pct: offer,
          contact_cost: contact,
          margin_pct: margin,
        },
      },
      fallbackName: "targeting-scenario.csv",
    });
  };

  if (filters.loading && !filters.data) return <LoadingBlock label="Loading customer filters…" />;
  if (filters.error) return <ErrorBlock message={filters.error} onRetry={filters.reload} />;

  return (
    <div className="page">
      <div className="sim-layout">
        <div className="sim-panel">
          <div className="card">
            <div className="card-head">
              <div>
                <h3 className="card-title">Campaign setup</h3>
                <p className="card-sub">Choose who to target and the campaign economics</p>
              </div>
              <button className="btn btn-ghost btn-sm" onClick={reset}><RotateCcw size={13} /> Reset</button>
            </div>
            <div className="card-body">
              <div className="control-block">
                <div className="control-label"><span>Segments</span><small>{segments.length === 0 ? "all segments" : `${segments.length} selected`}</small></div>
                <div className="chip-wrap">
                  {(filters.data?.segments ?? []).map((s) => (
                    <button
                      key={s}
                      className={`chip ${segments.includes(s) ? "on" : ""}`}
                      style={segments.includes(s) ? { borderColor: segmentColor(s), color: segmentColor(s), background: `${segmentColor(s)}1f` } : undefined}
                      onClick={() => toggle(segments, setSegments, s)}
                    >
                      <i className="seg-dot" style={{ background: segmentColor(s) }} /> {s}
                    </button>
                  ))}
                </div>
              </div>

              <div className="control-block">
                <div className="control-label"><span>Risk bands</span><small>{bands.length === 0 ? "all bands" : `${bands.length} selected`}</small></div>
                <div className="chip-wrap">
                  {bandOptions.map((b) => (
                    <button
                      key={b}
                      className={`chip ${bands.includes(b) ? "on" : ""}`}
                      style={bands.includes(b) ? { borderColor: BAND_COLORS[b] ?? "#64748B", color: BAND_COLORS[b] ?? "#64748B", background: `${BAND_COLORS[b] ?? "#64748B"}1f` } : undefined}
                      onClick={() => toggle(bands, setBands, b)}
                    >
                      <i className="seg-dot" style={{ background: BAND_COLORS[b] ?? "#64748B" }} /> {b}
                    </button>
                  ))}
                </div>
              </div>

              <div className="control-row">
                <div className="control-label"><span>Minimum churn probability</span><strong>{pct(minChurn * 100, 0)}</strong></div>
                <input type="range" min={0} max={0.95} step={0.05} value={minChurn} onChange={(e) => setMinChurn(Number(e.target.value))} aria-label="Minimum churn probability" />
              </div>
              <div className="control-row">
                <div className="control-label"><span>Max customers to contact</span><small>blank = no cap</small></div>
                <input
                  type="number"
                  min={1}
                  step={50}
                  placeholder="All eligible"
                  value={maxCustomers}
                  onChange={(e) => setMaxCustomers(e.target.value)}
                />
              </div>
              <div className="control-row">
                <div className="control-label"><span>Retention lift on at-risk CLV</span><strong>{lift}%</strong></div>
                <input type="range" min={0} max={50} step={1} value={lift} onChange={(e) => setLift(Number(e.target.value))} aria-label="Retention lift (%)" />
              </div>
              <div className="control-row">
                <div className="control-label"><span>Offer discount</span><strong>{offer}%</strong></div>
                <input type="range" min={0} max={40} step={1} value={offer} onChange={(e) => setOffer(Number(e.target.value))} aria-label="Offer discount (%)" />
              </div>
              <div className="control-row">
                <div className="control-label"><span>Contact cost per customer</span><strong>{gbp(contact, 2)}</strong></div>
                <input type="range" min={0} max={20} step={0.05} value={contact} onChange={(e) => setContact(Number(e.target.value))} aria-label="Contact cost per customer" />
              </div>
              <div className="control-row">
                <div className="control-label"><span>Gross margin on incremental revenue</span><strong>{margin}%</strong></div>
                <input type="range" min={1} max={95} step={1} value={margin} onChange={(e) => setMargin(Number(e.target.value))} aria-label="Gross margin on incremental revenue (%)" />
              </div>

              <InfoNote icon={<Calculator size={15} />}>
                <strong>Campaign math:</strong> incremental revenue = retention lift × predicted CLV (already probability-weighted by churn).
                Net profit = incremental revenue × (margin − offer discount) − target customers × contact cost. Fully churned
                customers (churn prob ≥ 100%) are excluded because there is no remaining value to save. Costs are in this
                workspace&apos;s currency.
              </InfoNote>
            </div>
          </div>
        </div>

        <div className="sim-results">
          {sim.error && <ErrorBlock message={sim.error} onRetry={() => runSim({ segments, risk_bands: bands, min_churn: minChurn, max_customers: maxCustomers.trim() === "" ? null : Math.max(1, Number(maxCustomers) || 1), retention_lift_pct: lift, offer_discount_pct: offer, contact_cost: contact, margin_pct: margin })} />}
          {!res && !sim.error && <LoadingBlock label="Running targeting simulation…" />}
          {res && (
            <>
              <div className="result-toolbar">
                <span className="muted">
                  {num(res.targeted.customers)} targeted of {num(res.eligible_customers)} eligible · {lift}% assumed retention lift
                </span>
                <DownloadButton
                  label="Export scenario CSV"
                  icon={<Download size={14} />}
                  title="Download the current targeting scenario, segment breakdown and sensitivity"
                  onDownload={exportScenario}
                />
              </div>
              <div className={`result-grid ${sim.loading ? "dim" : ""}`}>
                <StatCard
                  label="Customers targeted"
                  value={num(res.targeted.customers)}
                  icon={<Megaphone size={18} />}
                  accent="indigo"
                  sub={`${num(res.eligible_customers)} eligible after filters`}
                />
                <StatCard
                  label="Expected incremental revenue"
                  value={gbpCompact(res.targeted.expected_incremental_revenue)}
                  icon={<TrendingUp size={18} />}
                  accent="sky"
                  sub={`Gross margin ${gbpCompact(res.targeted.gross_margin)} at ${margin}%`}
                />
                <StatCard
                  label="Net incremental profit"
                  value={gbpCompact(res.targeted.net_incremental_profit)}
                  icon={<SlidersHorizontal size={18} />}
                  accent={res.targeted.net_incremental_profit >= 0 ? "teal" : "rose"}
                  sub={`After ${gbpCompact(res.targeted.discount_cost)} discounts + ${gbpCompact(res.targeted.contact_cost_total)} contact cost`}
                />
                <StatCard
                  label="ROI on campaign spend"
                  value={pct(res.targeted.roi_pct, 0)}
                  icon={<Target size={18} />}
                  accent={res.targeted.roi_pct >= 0 ? "amber" : "rose"}
                  sub={`Avg churn ${pct(res.targeted.avg_churn_prob * 100, 0)} · avg CLV ${gbp(res.targeted.avg_clv, 0)}`}
                />
              </div>

              {res.targeted.customers === 0 && (
                <InfoNote>
                  No customers match the current filters. Lower the minimum churn probability or select more segments / risk bands.
                </InfoNote>
              )}

              {res.targeted.customers > 0 && (
                <>
                  <section className="stack">
                    <ChartCard title="Outcome by segment" subtitle="Where the campaign creates (or destroys) value — segments ranked by net incremental profit">
                      <div className="outcome-grid">
                      <div className="table-wrap">
                        <table className="table">
                          <thead>
                            <tr>
                              <th>Segment</th>
                              <th className="num">Targeted</th>
                              <th className="num">Avg churn</th>
                              <th className="num">Incr. revenue</th>
                              <th className="num">Net profit</th>
                              <th className="num">ROI</th>
                            </tr>
                          </thead>
                          <tbody>
                            {res.by_segment.map((s) => (
                              <tr key={s.segment}>
                                <td className="strong"><span className="seg-dot" style={{ background: s.color }} /> {s.segment}</td>
                                <td className="num">{num(s.customers)} <span className="muted">({pct(s.share_pct, 0)})</span></td>
                                <td className="num">{pct(s.avg_churn_prob * 100, 0)}</td>
                                <td className="num">{gbpCompact(s.expected_incremental_revenue)}</td>
                                <td className={`num strong ${s.net_incremental_profit >= 0 ? "pos" : "neg"}`}>{gbpSigned(s.net_incremental_profit)}</td>
                                <td className={`num ${s.roi_pct >= 0 ? "pos" : "neg"}`}>{pct(s.roi_pct, 0)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      <div className="cost-breakdown">
                        <div><span>Incremental revenue</span><strong>{gbp(res.targeted.expected_incremental_revenue)}</strong></div>
                        <div><span>Gross margin ({margin}%)</span><strong className="pos">+{gbp(res.targeted.gross_margin)}</strong></div>
                        <div><span>Offer discount ({offer}%)</span><strong className="neg">−{gbp(res.targeted.discount_cost)}</strong></div>
                        <div><span>Contact cost ({num(res.targeted.customers)} × {gbp(contact, 2)})</span><strong className="neg">−{gbp(res.targeted.contact_cost_total)}</strong></div>
                        <div className="cost-total"><span>Net incremental profit</span><strong className={res.targeted.net_incremental_profit >= 0 ? "pos" : "neg"}>{gbpSigned(res.targeted.net_incremental_profit)}</strong></div>
                      </div>
                      </div>
                    </ChartCard>

                    <ChartCard title="Sensitivity to the retention-lift assumption" subtitle="Net incremental profit as the assumed campaign lift varies — the key uncertain input">
                      <div className="outcome-grid">
                      <ResponsiveContainer width="100%" height={240}>
                        <LineChart data={res.sensitivity} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
                          <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
                          <XAxis dataKey="retention_lift_pct" tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v) => `${v}%`} />
                          <YAxis tick={{ fill: "#8A90A0", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={axisMoney} width={64} />
                          <Tooltip content={<ChartTooltip labelFormatter={(v: number) => `${v}% retention lift`} formatter={(v: number) => gbp(v, 0)} />} />
                          <ReferenceLine y={0} stroke="rgba(148,163,184,0.4)" />
                          <ReferenceLine x={lift} stroke="#F8AF1C" strokeDasharray="4 4" label={{ value: `current ${lift}%`, position: "insideTopRight", fill: "#F8AF1C", fontSize: 11 }} />
                          <Line type="monotone" dataKey="net_incremental_profit" name="Net incremental profit" stroke="#3B9181" strokeWidth={2.6} dot={{ r: 3 }} />
                        </LineChart>
                      </ResponsiveContainer>
                      <div className="table-wrap mt-sm">
                        <table className="table">
                          <thead>
                            <tr>
                              <th>Retention lift</th>
                              <th className="num">Net profit</th>
                              <th className="num">ROI</th>
                              <th>Break-even?</th>
                            </tr>
                          </thead>
                          <tbody>
                            {res.sensitivity.map((s) => (
                              <tr key={s.retention_lift_pct} className={s.retention_lift_pct === lift ? "row-best" : ""}>
                                <td className="strong">{s.retention_lift_pct}%</td>
                                <td className={`num ${s.net_incremental_profit >= 0 ? "pos" : "neg"}`}>{gbpSigned(s.net_incremental_profit)}</td>
                                <td className={`num ${s.roi_pct >= 0 ? "pos" : "neg"}`}>{pct(s.roi_pct, 0)}</td>
                                <td>{s.net_incremental_profit >= 0 ? <Pill tone="good">profitable</Pill> : <Pill tone="bad">loss-making</Pill>}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      </div>
                    </ChartCard>
                  </section>

                  <ChartCard title="Is targeting better than blasting everyone?" subtitle="Contacting every eligible customer vs capping to the highest-CLV targets">
                    <div className="compare-grid">
                      <div className="compare-card">
                        <div className="compare-title">Targeted list (current)</div>
                        <div className="compare-big">{num(res.targeted.customers)} <span>customers</span></div>
                        <div className="compare-row"><span>Incremental revenue</span><strong>{gbp(res.targeted.expected_incremental_revenue)}</strong></div>
                        <div className="compare-row"><span>Net profit</span><strong className={res.targeted.net_incremental_profit >= 0 ? "pos" : "neg"}>{gbpSigned(res.targeted.net_incremental_profit)}</strong></div>
                        <div className="compare-row"><span>ROI</span><strong>{pct(res.targeted.roi_pct, 0)}</strong></div>
                      </div>
                      <div className="compare-vs">vs</div>
                      <div className="compare-card">
                        <div className="compare-title">Contact all eligible</div>
                        <div className="compare-big">{num(res.eligible_all.customers)} <span>customers</span></div>
                        <div className="compare-row"><span>Incremental revenue</span><strong>{gbp(res.eligible_all.expected_incremental_revenue)}</strong></div>
                        <div className="compare-row"><span>Net profit</span><strong className={res.eligible_all.net_incremental_profit >= 0 ? "pos" : "neg"}>{gbpSigned(res.eligible_all.net_incremental_profit)}</strong></div>
                        <div className="compare-row"><span>ROI</span><strong>{pct(res.eligible_all.roi_pct, 0)}</strong></div>
                      </div>
                    </div>
                    <InfoNote>
                      {res.eligible_all.customers === res.targeted.customers
                        ? "No cap is active, so both options are the same. Set a 'Max customers' cap to see the value of prioritising by predicted CLV."
                        : `Prioritising the top ${num(res.targeted.customers)} customers keeps ${pct((res.targeted.net_incremental_profit / Math.max(res.eligible_all.net_incremental_profit, 1)) * 100, 0)} of the incremental profit while contacting ${pct((res.targeted.customers / Math.max(res.eligible_all.customers, 1)) * 100, 0)} of the audience.`}
                    </InfoNote>
                  </ChartCard>
                </>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
