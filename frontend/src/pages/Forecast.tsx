import { useMemo, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CheckCircle2, Clock3, GaugeCircle, LineChart, Target } from "lucide-react";
import { useApi } from "../api";
import type { Forecast } from "../types";
import { gbp, gbpCompact, num, pct, signedPct, weekLabel } from "../format";
import { ChartCard, ChartTooltip, ErrorBlock, InfoNote, LoadingBlock, StatCard } from "../components/ui";

interface ChartPoint {
  week: string;
  actual?: number;
  holdoutPred?: number;
  forecast?: number;
  lower?: number;
  band?: number;
  upper?: number;
}

export default function ForecastPage() {
  const { data, loading, error, reload } = useApi<Forecast>("/api/forecast");
  const [seriesName, setSeriesName] = useState("Total");

  const selected = data?.series[seriesName] ?? data?.series["Total"];

  const chartData = useMemo<ChartPoint[]>(() => {
    if (!data || !selected) return [];
    const map = new Map<string, ChartPoint>();
    const get = (w: string): ChartPoint => {
      let p = map.get(w);
      if (!p) {
        p = { week: w };
        map.set(w, p);
      }
      return p;
    };
    selected.history.forEach((h) => {
      get(h.week).actual = h.actual;
    });
    selected.holdout.forEach((h) => {
      const p = get(h.week);
      p.holdoutPred = h.predicted;
    });
    // bridge holdout prediction line from the origin week's actual value
    const firstHoldoutWeek = selected.holdout[0]?.week;
    if (firstHoldoutWeek) {
      const idx = selected.history.findIndex((h) => h.week === firstHoldoutWeek);
      if (idx > 0) {
        const prev = selected.history[idx - 1];
        get(prev.week).holdoutPred = prev.actual;
      }
    }
    selected.future.forEach((f, i) => {
      const p = get(f.week);
      p.forecast = f.predicted;
      p.lower = f.lower;
      p.upper = f.upper;
      p.band = Math.max(0, f.upper - f.lower);
      if (i === 0) {
        const lastActual = selected.history[selected.history.length - 1];
        if (lastActual) {
          const bridge = get(lastActual.week);
          bridge.forecast = lastActual.actual;
        }
      }
    });
    return Array.from(map.values()).sort((a, b) => a.week.localeCompare(b.week));
  }, [data, selected]);

  if (loading && !data) return <LoadingBlock label="Loading forecast artefacts…" />;
  if (error) return <ErrorBlock message={error} onRetry={reload} />;
  if (!data || !selected) return null;

  const futureSum = selected.future.reduce((s, f) => s + f.predicted, 0);
  const lowerSum = selected.future.reduce((s, f) => s + f.lower, 0);
  const upperSum = selected.future.reduce((s, f) => s + f.upper, 0);
  const futureAvg = futureSum / Math.max(1, selected.future.length);
  const holdoutStart = data.holdout.start;
  const holdoutEnd = data.holdout.end;

  const comparisonRows = Object.entries(data.comparison)
    .map(([model, m]) => ({ model, ...m }))
    .sort((a, b) => (a.wmape ?? 0) - (b.wmape ?? 0));
  const bestWmape = Math.min(...comparisonRows.map((r) => r.wmape ?? 999));

  const perSeries = data.categories.map((c) => ({
    name: c,
    wmape: data.series[c].metrics.wmape,
    mae: data.series[c].metrics.mae,
    rmse: data.series[c].metrics.rmse,
  }));
  const maxSeriesWmape = Math.max(...perSeries.map((p) => p.wmape));

  return (
    <div className="page">
      <section className="kpi-grid kpi-grid-5">
        <StatCard
          label={`Backtest WMAPE · ${seriesName}`}
          value={pct(selected.metrics.wmape, 2)}
          icon={<Target size={18} />}
          accent="teal"
          sub="Weighted MAPE over 12 holdout weeks"
        />
        <StatCard
          label={`MAE · ${seriesName}`}
          value={gbp(selected.metrics.mae)}
          icon={<GaugeCircle size={18} />}
          accent="indigo"
          sub={`RMSE ${gbp(selected.metrics.rmse)}`}
        />
        <StatCard
          label="Next 8 weeks (point forecast)"
          value={gbpCompact(futureSum)}
          icon={<LineChart size={18} />}
          accent="sky"
          sub={`${gbpCompact(futureAvg)} average per week`}
        />
        <StatCard
          label="Selected model"
          value={data.best_model}
          icon={<CheckCircle2 size={18} />}
          accent="amber"
          sub={`Chosen on holdout WMAPE · ${data.future_horizon_weeks}-week horizon`}
        />
        <StatCard
          label="History"
          value={`${data.n_weeks_history} wks`}
          icon={<Clock3 size={18} />}
          accent="violet"
          sub={`Backtest: ${holdoutStart} → ${holdoutEnd}`}
        />
      </section>

      <ChartCard
        title="Weekly revenue: actuals, backtest and 8-week forecast"
        subtitle="Solid line = actual weekly revenue · dashed amber = holdout backtest prediction · indigo line + shaded band = point forecast with 80% interval (P10–P90)"
        right={
          <div className="series-picker">
            <label htmlFor="series-select">Series</label>
            <select id="series-select" value={seriesName} onChange={(e) => setSeriesName(e.target.value)}>
              {data.categories.map((c) => (
                <option key={c} value={c}>
                  {c === "Total" ? "Total (all categories)" : c}
                </option>
              ))}
            </select>
          </div>
        }
        footer={
          <div className="legend-inline">
            <span><i className="swatch" style={{ background: "#2dd4bf" }} /> Actual</span>
            <span><i className="swatch dashed" style={{ borderColor: "#f59e0b" }} /> Holdout prediction</span>
            <span><i className="swatch" style={{ background: "#818cf8" }} /> Future forecast</span>
            <span><i className="swatch band" style={{ background: "rgba(129,140,248,0.3)" }} /> 80% prediction band</span>
            <span><i className="swatch dashed" style={{ borderColor: "#64748b" }} /> Holdout split</span>
          </div>
        }
      >
        <ResponsiveContainer width="100%" height={380}>
          <ComposedChart data={chartData} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="actualFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#2dd4bf" stopOpacity={0.18} />
                <stop offset="100%" stopColor="#2dd4bf" stopOpacity={0.0} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke="rgba(148,163,184,0.10)" vertical={false} />
            <XAxis
              dataKey="week"
              tickFormatter={weekLabel}
              tick={{ fill: "#8494ad", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              minTickGap={44}
            />
            <YAxis
              tick={{ fill: "#8494ad", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              tickFormatter={(v) => `£${gbpCompact(v).replace("£", "")}`}
              width={56}
            />
            <Tooltip
              content={
                <ChartTooltip
                  labelFormatter={(w: string) => `Week of ${weekLabel(w)}`}
                  formatter={(v: number, p: any) => {
                    const key = p?.dataKey;
                    if (key === "band" || key === "lower") return null;
                    return gbp(v, 0);
                  }}
                />
              }
              cursor={{ stroke: "rgba(148,163,184,0.35)", strokeDasharray: "4 4" }}
            />
            <Area type="monotone" dataKey="actual" name="Actual" stroke="#2dd4bf" strokeWidth={2.2} fill="url(#actualFill)" dot={false} connectNulls={false} />
            <Area stackId="band" dataKey="lower" stroke="none" fill="none" fillOpacity={0} legendType="none" tooltipType="none" />
            <Area stackId="band" dataKey="band" name="80% band" stroke="none" fill="#818cf8" fillOpacity={0.2} legendType="none" tooltipType="none" />
            <Line type="monotone" dataKey="holdoutPred" name="Holdout prediction" stroke="#f59e0b" strokeWidth={2.2} strokeDasharray="6 4" dot={false} connectNulls={false} />
            <Line type="monotone" dataKey="forecast" name="Forecast" stroke="#818cf8" strokeWidth={2.6} dot={false} connectNulls={false} />
            <ReferenceLine x={holdoutStart} stroke="#64748b" strokeDasharray="4 4" label={{ value: "Backtest start", position: "insideTopLeft", fill: "#94a3b8", fontSize: 11 }} />
          </ComposedChart>
        </ResponsiveContainer>
      </ChartCard>

      <section className="grid grid-2">
        <ChartCard title={`Holdout comparison — Total revenue (${data.holdout.weeks} weeks)`} subtitle="All models scored on the same future window; lower is better">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th className="num">WMAPE</th>
                  <th className="num">MAE</th>
                  <th className="num">RMSE</th>
                  <th className="num">vs best</th>
                </tr>
              </thead>
              <tbody>
                {comparisonRows.map((r) => {
                  const isBest = (r.wmape ?? 999) <= bestWmape;
                  return (
                    <tr key={r.model} className={isBest ? "row-best" : ""}>
                      <td className="strong">
                        {r.model} {isBest && <span className="tag tag-good">best</span>}
                      </td>
                      <td className="num strong">{pct(r.wmape ?? 0, 2)}</td>
                      <td className="num">{gbp(r.mae)}</td>
                      <td className="num">{gbp(r.rmse)}</td>
                      <td className="num muted">{(r.wmape ?? 0) <= bestWmape ? "—" : `+${((r.wmape ?? 0) - bestWmape).toFixed(2)} pts`}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <InfoNote>
            The backtest simulates real deployment: the model that produced these predictions was trained only on weeks up to{" "}
            <strong>{data.holdout.origin_week}</strong> and scored on the following {data.holdout.weeks} weeks ({holdoutStart} → {holdoutEnd}).
            The future forecast is produced by refitting the same specification on all history.
          </InfoNote>
        </ChartCard>

        <ChartCard title="Next 8 weeks — forecast table" subtitle={`Point forecast with 80% prediction band for ${seriesName}`}>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Week starting</th>
                  <th className="num">Forecast</th>
                  <th className="num">Lower (P10)</th>
                  <th className="num">Upper (P90)</th>
                  <th className="num">P90 − P10</th>
                </tr>
              </thead>
              <tbody>
                {selected.future.map((f) => (
                  <tr key={f.week}>
                    <td className="strong">{weekLabel(f.week)}</td>
                    <td className="num strong">{gbp(f.predicted)}</td>
                    <td className="num muted">{gbp(f.lower)}</td>
                    <td className="num muted">{gbp(f.upper)}</td>
                    <td className="num">{gbp(f.upper - f.lower, 0)}</td>
                  </tr>
                ))}
                <tr className="row-total">
                  <td className="strong">Total</td>
                  <td className="num strong">{gbp(futureSum)}</td>
                  <td className="num muted">{gbp(lowerSum)}</td>
                  <td className="num muted">{gbp(upperSum)}</td>
                  <td className="num">{gbp(upperSum - lowerSum, 0)}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p className="fine-print">
            P90 − P10 is the width of the 80% prediction interval in pounds. The week of 26 Dec is expected to be a near-closed
            post-Christmas week (as it was in 2010), so its point forecast is tiny and its interval spans from almost nothing to
            a normal trading week — read that week as "low or normal", not as a precise number.
          </p>
        </ChartCard>
      </section>

      <section className="grid grid-1-2">
        <ChartCard title="Forecast drivers" subtitle="LightGBM gain-based feature importance (share of total gain, %)">
          <div className="imp-list">
            {data.feature_importance.map((f, i) => (
              <div className="imp-row" key={f.feature}>
                <span className="imp-rank">{i + 1}</span>
                <span className="imp-name">{f.feature}</span>
                <div className="imp-track">
                  <div
                    className="imp-fill"
                    style={{
                      width: `${(f.importance_pct / data.feature_importance[0].importance_pct) * 100}%`,
                      background: i < 3 ? "linear-gradient(90deg,#2dd4bf,#38bdf8)" : "rgba(129,140,248,0.8)",
                    }}
                  />
                </div>
                <span className="imp-val">{pct(f.importance_pct, 1)}</span>
              </div>
            ))}
          </div>
        </ChartCard>

        <ChartCard title="Accuracy by category" subtitle="Backtest WMAPE (%) of the selected model per series — Total is the most accurate">
          <div className="hbars-compact">
            {perSeries
              .sort((a, b) => a.wmape - b.wmape)
              .map((p) => (
                <div className="hbar-row" key={p.name}>
                  <span className="hbar-label">{p.name === "Total" ? "Total" : p.name}</span>
                  <div className="hbar-track">
                    <div
                      className="hbar-fill"
                      style={{
                        width: `${Math.max(3, (p.wmape / maxSeriesWmape) * 100)}%`,
                        background: p.name === "Total" ? "linear-gradient(90deg,#2dd4bf,#38bdf8)" : p.wmape < 25 ? "rgba(129,140,248,0.8)" : "rgba(245,158,11,0.8)",
                      }}
                    />
                  </div>
                  <span className="hbar-val">{pct(p.wmape, 1)}</span>
                </div>
              ))}
          </div>
          <InfoNote>
            Small categories (Jewellery, Bath &amp; Beauty, Toys &amp; Games) have high revenue variance week-to-week, so their
            relative error is larger. Aggregated forecasts stay well-calibrated; category-level numbers should be read with that
            in mind. Two zero-sales weeks (post-Christmas closures) are included as zero-revenue weeks.
          </InfoNote>
        </ChartCard>
      </section>
    </div>
  );
}
