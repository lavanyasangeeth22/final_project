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
import { Clock3, Download, GaugeCircle, LineChart, Target } from "lucide-react";
import { downloadFile, useApi } from "../api";
import { useWorkspace } from "../workspace";
import type { Forecast } from "../types";
import { axisMoney, gbp, gbpCompact, num, pct, weekLabel } from "../format";
import { ChartCard, ChartTooltip, DownloadButton, EmptyBlock, ErrorBlock, LoadingBlock, StatCard } from "../components/ui";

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
  const ws = useWorkspace();
  const { data, loading, error, reload } = useApi<Forecast>("/api/forecast");
  const [seriesName, setSeriesName] = useState("Total");

  const seriesKeys = useMemo(() => {
    if (!data?.series) return [];
    const keys = Object.keys(data.series);
    const ordered = [
      ...(data.series["Total"] ? ["Total"] : []),
      ...(data.categories ?? []).filter((c) => c !== "Total" && data.series[c]),
      ...keys.filter((k) => k !== "Total" && !(data.categories ?? []).includes(k)),
    ];
    return Array.from(new Set(ordered));
  }, [data]);

  const activeName = data?.series?.[seriesName] ? seriesName : seriesKeys[0] ?? "Total";
  const selected = data?.series?.[activeName];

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

  const horizon = data.future_horizon_weeks ?? selected.future.length;
  const futureSum = selected.future.reduce((s, f) => s + f.predicted, 0);
  const lowerSum = selected.future.reduce((s, f) => s + f.lower, 0);
  const upperSum = selected.future.reduce((s, f) => s + f.upper, 0);
  const futureAvg = futureSum / Math.max(1, selected.future.length);
  const holdoutStart = data.holdout.start;
  const holdoutEnd = data.holdout.end;
  const holdoutWeeks = data.holdout.weeks;

  const comparisonRows = Object.entries(data.comparison ?? {})
    .map(([model, m]) => ({ model, ...m }))
    .sort((a, b) => (a.wmape ?? 0) - (b.wmape ?? 0));
  const bestWmape = comparisonRows.length ? Math.min(...comparisonRows.map((r) => r.wmape ?? 999)) : 0;

  const perSeries = seriesKeys
    .filter((name) => data.series[name]?.metrics)
    .map((name) => ({
      name,
      wmape: data.series[name].metrics.wmape,
      mae: data.series[name].metrics.mae,
      rmse: data.series[name].metrics.rmse,
    }));
  const maxSeriesWmape = Math.max(0.01, ...perSeries.map((p) => p.wmape));

  return (
    <div className="page">
      <section className="kpi-grid kpi-grid-4">
        <StatCard
          label={`Backtest accuracy · ${activeName}`}
          value={pct(selected.metrics.wmape, 2)}
          icon={<Target size={18} />}
          accent="teal"
          sub={`Error over ${holdoutWeeks} holdout weeks`}
        />
        <StatCard
          label={`Avg weekly error · ${activeName}`}
          value={gbp(selected.metrics.mae)}
          icon={<GaugeCircle size={18} />}
          accent="indigo"
          sub="Mean absolute weekly difference"
        />
        <StatCard
          label={`Next ${horizon} weeks (forecast)`}
          value={gbpCompact(futureSum)}
          icon={<LineChart size={18} />}
          accent="sky"
          sub={`${gbpCompact(futureAvg)} average per week`}
        />
        <StatCard
          label="History"
          value={`${data.n_weeks_history} wks`}
          icon={<Clock3 size={18} />}
          accent="violet"
          sub={`Window: ${holdoutStart} → ${holdoutEnd}`}
        />
      </section>

      <ChartCard
        title={`Weekly revenue: actuals, backtest and ${horizon}-week forecast`}
        subtitle="Solid line = actual weekly revenue · dashed amber = holdout backtest prediction · indigo line + shaded band = point forecast with 80% interval (P10–P90)"
        right={
          <div className="chart-actions">
            <div className="series-picker">
              <label htmlFor="series-select">Series</label>
              <select id="series-select" value={activeName} onChange={(e) => setSeriesName(e.target.value)}>
                {seriesKeys.map((c) => (
                  <option key={c} value={c}>
                    {c === "Total" ? "Total (all categories)" : c}
                  </option>
                ))}
              </select>
            </div>
            <DownloadButton
              label="Export CSV"
              icon={<Download size={14} />}
              title={`Download the ${activeName} forecast as CSV`}
              onDownload={() =>
                downloadFile(
                  `/api/workspaces/${encodeURIComponent(ws.activeId)}/exports/forecast.csv?series=${encodeURIComponent(activeName)}`,
                  { workspace: null, fallbackName: "forecast.csv" },
                )
              }
            />
          </div>
        }
        footer={
          <div className="legend-inline">
            <span><i className="swatch" style={{ background: "#3B9181" }} /> Actual</span>
            <span><i className="swatch dashed" style={{ borderColor: "#F8AF1C" }} /> Holdout prediction</span>
            <span><i className="swatch" style={{ background: "#4734F6" }} /> Future forecast</span>
            <span><i className="swatch band" style={{ background: "rgba(71,52,246,0.3)" }} /> 80% prediction band</span>
            <span><i className="swatch dashed" style={{ borderColor: "#646A78" }} /> Holdout split</span>
          </div>
        }
      >
        {chartData.length === 0 ? (
          <EmptyBlock message="No forecast points are available for this series." />
        ) : (
          <ResponsiveContainer width="100%" height={380}>
            <ComposedChart data={chartData} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="actualFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#3B9181" stopOpacity={0.18} />
                  <stop offset="100%" stopColor="#3B9181" stopOpacity={0.0} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="rgba(22,18,16,0.07)" vertical={false} />
              <XAxis
                dataKey="week"
                tickFormatter={weekLabel}
                tick={{ fill: "#8A90A0", fontSize: 11 }}
                axisLine={false}
                tickLine={false}
                minTickGap={44}
              />
              <YAxis
                tick={{ fill: "#8A90A0", fontSize: 11 }}
                axisLine={false}
                tickLine={false}
                tickFormatter={axisMoney}
                width={64}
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
                cursor={{ stroke: "#B4BDCA", strokeDasharray: "4 4" }}
              />
              <Area type="monotone" dataKey="actual" name="Actual" stroke="#3B9181" strokeWidth={2.2} fill="url(#actualFill)" dot={false} connectNulls={false} />
              <Area stackId="band" dataKey="lower" stroke="none" fill="none" fillOpacity={0} legendType="none" tooltipType="none" />
              <Area stackId="band" dataKey="band" name="80% band" stroke="none" fill="#4734F6" fillOpacity={0.2} legendType="none" tooltipType="none" />
              <Line type="monotone" dataKey="holdoutPred" name="Holdout prediction" stroke="#F8AF1C" strokeWidth={2.2} strokeDasharray="6 4" dot={false} connectNulls={false} />
              <Line type="monotone" dataKey="forecast" name="Forecast" stroke="#4734F6" strokeWidth={2.6} dot={false} connectNulls={false} />
              {holdoutStart && (
                <ReferenceLine x={holdoutStart} stroke="#646A78" strokeDasharray="4 4" label={{ value: "Backtest start", position: "insideTopLeft", fill: "#B4BDCA", fontSize: 11 }} />
              )}
            </ComposedChart>
          </ResponsiveContainer>
        )}
      </ChartCard>

      <section className="grid grid-2">
        <ChartCard title={`Next ${horizon} weeks — forecast table`} subtitle={`Expected weekly revenue with 80% range for ${activeName}`}>
          {selected.future.length === 0 ? (
            <EmptyBlock message="No future forecast rows are available for this series." />
          ) : (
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
          )}
        </ChartCard>

        <ChartCard title="Accuracy by category" subtitle="Lower percentage means more accurate predictions">
          {perSeries.length === 0 ? (
            <EmptyBlock message="No per-series accuracy is available." />
          ) : (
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
                          background:
                            p.name === "Total"
                              ? "linear-gradient(90deg,#3B9181,#3B82F6)"
                              : p.wmape < 25
                                ? "rgba(71,52,246,0.8)"
                                : "rgba(248,175,28,0.8)",
                        }}
                      />
                    </div>
                    <span className="hbar-val">{pct(p.wmape, 1)}</span>
                  </div>
                ))}
            </div>
          )}
        </ChartCard>
      </section>
    </div>
  );
}
