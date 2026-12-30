import { useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import {
  AlertTriangle,
  BrainCircuit,
  CalendarRange,
  CheckCircle2,
  Database,
  Download,
  Info,
  LayoutDashboard,
  Loader2,
  Menu,
  RefreshCw,
  SlidersHorizontal,
  Sparkles,
  TrendingUp,
  UserMinus,
  Users,
  X,
} from "lucide-react";
import Assistant from "./Assistant";
import AccountMenu from "./AccountMenu";
import WorkspaceSwitcher, { stateLabel, stateTone } from "./WorkspaceSwitcher";
import UploadWizard from "./UploadWizard";
import SettingsModal from "./SettingsModal";
import JobProgress from "./JobProgress";
import { ModuleUnavailableCard, ErrorBlock, LoadingBlock } from "./ui";
import { downloadFile, ApiError } from "../api";
import { useAuth } from "../auth";
import { useWorkspace, versionKeyOf } from "../workspace";
import { monthYearLabel, num } from "../format";
import type { ModuleKey } from "../types";

const NAV: {
  to: string;
  label: string;
  short: string;
  icon: typeof LayoutDashboard;
  end?: boolean;
  module: ModuleKey | ModuleKey[];
}[] = [
  { to: "/", label: "Overview", short: "Overview", icon: LayoutDashboard, end: true, module: "overview" },
  { to: "/forecast", label: "Demand Forecast", short: "Forecast", icon: TrendingUp, module: "forecast" },
  { to: "/segments", label: "Customer Segments", short: "Segments", icon: Users, module: "segments" },
  { to: "/churn-clv", label: "Churn & CLV", short: "Churn & CLV", icon: UserMinus, module: "churn_clv" },
  { to: "/simulator", label: "Decision Simulator", short: "Simulator", icon: SlidersHorizontal, module: ["elasticity", "targeting"] },
  { to: "/insights", label: "Model Insights", short: "Insights", icon: BrainCircuit, module: "insights" },
];

export function BrandMark() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id="rpGrad" x1="3" y1="3" x2="21" y2="21" gradientUnits="userSpaceOnUse">
          <stop stopColor="#4734F6" />
          <stop offset="1" stopColor="#3B82F6" />
        </linearGradient>
      </defs>
      <rect x="3" y="9" width="4.6" height="12" rx="2.3" fill="url(#rpGrad)" />
      <rect x="9.7" y="3" width="4.6" height="18" rx="2.3" fill="url(#rpGrad)" />
      <rect x="16.4" y="12" width="4.6" height="8.6" rx="2.3" fill="url(#rpGrad)" />
    </svg>
  );
}

export default function Layout() {
  const loc = useLocation();
  const ws = useWorkspace();
  const auth = useAuth();
  const [open, setOpen] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [reportBusy, setReportBusy] = useState(false);
  const tabsRef = useRef<HTMLElement | null>(null);
  const detail = ws.detail;

  useEffect(() => {
    setOpen(false);
    window.scrollTo({ top: 0 });
    setActionError(null);
    const active = tabsRef.current?.querySelector<HTMLElement>(".top-tab.active");
    if (active && tabsRef.current) {
      const strip = tabsRef.current;
      const left = active.offsetLeft - strip.clientWidth / 2 + active.clientWidth / 2;
      strip.scrollTo({ left: Math.max(0, left), behavior: "smooth" });
    }
  }, [loc.pathname]);

  /* Auto-dismiss transient notices. */
  useEffect(() => {
    if (!ws.notice) return;
    const t = window.setTimeout(() => ws.clearNotice(), 10000);
    return () => window.clearTimeout(t);
  }, [ws.notice, ws.clearNotice]);

  const readyish = !!detail && !!detail.active_version && (detail.state === "ready" || detail.state === "ready_with_warnings");
  const blockingJob = !!detail && !readyish && ["queued", "running", "failed", "draft"].includes(detail.state);
  const failedRerun = readyish && detail?.latest_job?.state === "failed";
  const jobRunning = detail?.state === "queued" || detail?.state === "running";

  const startDate = detail?.source?.date_start ?? detail?.windows?.feature_start ?? null;
  const endDate = detail?.source?.date_end ?? detail?.windows?.outcome_end ?? detail?.windows?.feature_end ?? null;
  const rangeLabel = startDate && endDate ? `${monthYearLabel(startDate)} – ${monthYearLabel(endDate)}` : "";

  const horizon = detail?.config?.forecast_horizon_weeks ?? 8;
  const effMonths = detail?.windows?.eff_outcome_months ?? detail?.counts?.effective_outcome_months ?? detail?.config?.outcome_months ?? 12;
  const spanMonths = detail?.counts?.span_months;

  const meta = useMemo(() => {
    const cleanLines = detail?.counts?.rows_clean;
    const spanText = rangeLabel || (spanMonths ? `${spanMonths} months` : "your sales history");
    switch (loc.pathname) {
      case "/":
        return {
          title: "Overview",
          subtitle: `Business performance across ${spanText}${cleanLines ? ` · ${num(cleanLines)} clean order lines` : ""}`,
        };
      case "/forecast":
        return {
          title: "Demand Forecast",
          subtitle: `Weekly revenue outlook with backtested accuracy, 80% prediction bands and a forward horizon of ${horizon} weeks`,
        };
      case "/segments":
        return {
          title: "Customer Segments",
          subtitle: "Behavioural segmentation from recency, frequency and spend",
        };
      case "/churn-clv":
        return {
          title: "Churn & Customer Lifetime Value",
          subtitle: `Predicted churn risk, future-${effMonths}-month spend, and prioritised retention targets`,
        };
      case "/simulator":
        return {
          title: "Decision Simulator",
          subtitle: "What-if analysis for pricing decisions and retention campaigns",
        };
      case "/insights":
        return {
          title: "Model Insights",
          subtitle: "How the models were built, validated and where their limits are",
        };
      default:
        return { title: "RetailPulse", subtitle: "" };
    }
  }, [loc.pathname, rangeLabel, spanMonths, horizon, effMonths, detail?.counts?.rows_clean]);

  const navEntry = NAV.find((n) => n.to === loc.pathname);
  let gateModule: ModuleKey | null = null;
  if (navEntry && readyish) {
    if (Array.isArray(navEntry.module)) {
      if (!navEntry.module.some((k) => ws.moduleAvailable(k))) gateModule = navEntry.module[0];
    } else if (!ws.moduleAvailable(navEntry.module)) {
      gateModule = navEntry.module;
    }
  }

  const itemAvailable = (m: ModuleKey | ModuleKey[]): boolean => {
    if (Array.isArray(m)) return m.some((k) => ws.moduleAvailable(k));
    return ws.moduleAvailable(m);
  };

  const retry = async () => {
    if (retrying || !ws.activeId || !ws.canEditActive) return;
    setRetrying(true);
    setActionError(null);
    try {
      await ws.runWorkspace(ws.activeId);
    } catch (e: any) {
      setActionError(e instanceof ApiError ? e.detail : e?.message ?? "Could not start the analysis.");
    } finally {
      setRetrying(false);
    }
  };

  const downloadReport = async () => {
    if (reportBusy || !readyish) return;
    setReportBusy(true);
    try {
      await downloadFile(`/api/workspaces/${encodeURIComponent(ws.activeId)}/report.pdf`, {
        workspace: null,
        fallbackName: `${detail?.name ?? "retailpulse"}-report.pdf`,
      });
    } catch (e: any) {
      ws.setNotice(e instanceof ApiError ? e.detail : e?.message ?? "Could not build the PDF report.");
    } finally {
      setReportBusy(false);
    }
  };

  const pageKey = `${ws.activeId}|${versionKeyOf(detail)}|${detail?.config?.currency ?? ""}`;
  const statusText = detail
    ? detail.needs_rerun
      ? "Rerun needed"
      : detail.state === "queued"
        ? "Analysis queued"
        : detail.state === "running"
          ? "Analysis running"
          : detail.state === "failed"
            ? "Analysis failed"
            : detail.state === "ready_with_warnings"
              ? "Some modules limited"
              : "Models trained · snapshot current"
    : ws.detailLoading
      ? "Connecting…"
      : "Workspace unavailable";
  const statusTitle =
    detail?.state === "ready_with_warnings"
      ? "Models trained · some modules limited"
      : detail?.needs_rerun
        ? "Settings changed · rerun needed"
        : statusText;

  const railName = detail?.name ?? ws.activeSummary?.name ?? "RetailPulse";
  const railSub = detail
    ? [
        detail.counts?.rows_clean != null ? `${num(detail.counts.rows_clean)} clean lines` : null,
        rangeLabel || null,
      ]
        .filter(Boolean)
        .join(" · ") || "Workspace dataset"
    : "Loading dataset…";

  return (
    <>
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      <div className={`app-shell ${open ? "nav-open" : ""}`}>
        <div className="app-frame">
          <aside className="rail" aria-label="Primary navigation">
            <div className="rail-top">
              <NavLink to="/" className="rail-logo" aria-label="RetailPulse home" onClick={() => setOpen(false)}>
                <BrandMark />
                <span className="rail-brand-name">RetailPulse</span>
              </NavLink>
              <button className="rail-close" onClick={() => setOpen(false)} aria-label="Close navigation">
                <X size={17} />
              </button>
            </div>

            <nav className="rail-nav" aria-label="Modules">
              {NAV.map((item) => {
                const Icon = item.icon;
                const off = readyish && !itemAvailable(item.module);
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    title={off ? `${item.label} — not available for this dataset` : item.label}
                    aria-label={item.label}
                    className={({ isActive }) => `rail-item ${isActive ? "active" : ""} ${off ? "is-off" : ""}`}
                    onClick={() => setOpen(false)}
                  >
                    <span className="rail-icon">
                      <Icon size={19} strokeWidth={1.9} />
                    </span>
                    <span className="rail-label">{item.label}</span>
                    {off && <span className="rail-off-dot" aria-hidden="true" />}
                  </NavLink>
                );
              })}
            </nav>

            <div className="rail-foot">
              <span className="rail-static" title={`${railName} · ${railSub}`} aria-hidden="true">
                <Database size={18} strokeWidth={1.9} />
              </span>
              <div className="rail-meta">
                <strong title={railName}>{railName}</strong>
                <span title={railSub}>{railSub}</span>
                <span>RetailPulse v1.1 · Business Analytics</span>
              </div>
            </div>
          </aside>

          <button className="nav-backdrop" aria-label="Close navigation" onClick={() => setOpen(false)} />

          <div className="main">
            <header className="topbar">
              <button className="menu-btn icon-btn" onClick={() => setOpen(true)} aria-label="Open navigation">
                <Menu size={19} />
              </button>

              <WorkspaceSwitcher />

              <nav className="top-tabs" ref={tabsRef} aria-label="Pages">
                {NAV.map((item) => {
                  const Icon = item.icon;
                  const off = readyish && !itemAvailable(item.module);
                  return (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      end={item.end}
                      className={({ isActive }) => `top-tab ${isActive ? "active" : ""} ${off ? "is-off" : ""}`}
                      title={off ? `${item.label} — not available for this dataset` : item.label}
                    >
                      <Icon size={15} strokeWidth={2} />
                      <span>{item.short}</span>
                      {off && <i className="top-tab-off" aria-hidden="true" />}
                    </NavLink>
                  );
                })}
              </nav>

              <div className="topbar-right">
                {rangeLabel && (
                  <span className="top-pill range-pill" title="Date range in this workspace">
                    <CalendarRange size={14} /> {rangeLabel}
                  </span>
                )}
                <span className={`live-pill tone-${stateTone(detail?.state, !!detail?.needs_rerun)}`} title={statusTitle}>
                  {jobRunning ? (
                    <Loader2 size={13} className="spin" aria-hidden="true" />
                  ) : detail?.state === "failed" ? (
                    <AlertTriangle size={13} aria-hidden="true" />
                  ) : (
                    <span className="live-dot" />
                  )}
                  <span className="live-pill-text">{statusText}</span>
                </span>
                <button
                  type="button"
                  className="icon-btn top-report-btn"
                  onClick={downloadReport}
                  disabled={!readyish || reportBusy}
                  aria-label="Download PDF report"
                  title={readyish ? "Download PDF report" : "The report is available once the analysis has finished"}
                >
                  {reportBusy ? <Loader2 size={16} className="spin" /> : <Download size={16} />}
                  <span className="top-report-label">Report</span>
                </button>
                <NavLink to="/insights" className="round-btn" aria-label="Model notes & methods" title="Model notes & methods">
                  <Sparkles size={17} strokeWidth={1.9} />
                </NavLink>
                <AccountMenu />
              </div>
            </header>

            <main className="content" id="main-content" tabIndex={-1}>
              <div className="page-head">
                <div className="page-head-text">
                  <h1 className="page-title">{meta.title}</h1>
                  <p className="page-subtitle">{meta.subtitle}</p>
                </div>
                <div className="page-orb" aria-hidden="true">
                  <span className="orb-core" />
                </div>
              </div>

              {auth.demoPreview && (
                <div className="notice-banner demo-preview-banner" role="status">
                  <Info size={15} aria-hidden="true" />
                  <span>
                    <strong>You&rsquo;re exploring the public demo.</strong> Sign in to open your organisation&rsquo;s private
                    workspaces and data.
                  </span>
                  <button type="button" className="btn btn-sm btn-accent" onClick={auth.exitDemoPreview}>
                    Sign in
                  </button>
                </div>
              )}

              {ws.notice && (
                <div className="notice-banner" role="status">
                  <Info size={15} aria-hidden="true" />
                  <span>{ws.notice}</span>
                  <button type="button" className="notice-close" onClick={ws.clearNotice} aria-label="Dismiss message">
                    <X size={14} />
                  </button>
                </div>
              )}

              {detail?.needs_rerun && readyish && !blockingJob && (
                <div className="notice-banner warn" role="status">
                  <RefreshCw size={15} aria-hidden="true" />
                  <span>
                    <strong>Settings changed since the last run.</strong> Results below are from the previous version — rerun the
                    analysis to apply your new settings.
                  </span>
                  {ws.canEditActive ? (
                    <button type="button" className="btn btn-sm" onClick={retry} disabled={retrying || jobRunning}>
                      <RefreshCw size={13} className={retrying ? "spin" : ""} /> {retrying ? "Queuing…" : "Rerun analysis"}
                    </button>
                  ) : (
                    <span className="banner-role-note">Read-only access — ask an editor to rerun.</span>
                  )}
                </div>
              )}

              {failedRerun && !blockingJob && (
                <div className="notice-banner warn" role="status">
                  <AlertTriangle size={15} aria-hidden="true" />
                  <span>
                    <strong>The last rerun failed{detail?.last_error ? `: ${detail.last_error}` : "."}</strong> The previous ready
                    version is still shown below.
                  </span>
                  {ws.canEditActive ? (
                    <button type="button" className="btn btn-sm" onClick={retry} disabled={retrying || jobRunning}>
                      <RefreshCw size={13} className={retrying ? "spin" : ""} /> {retrying ? "Queuing…" : "Retry analysis"}
                    </button>
                  ) : (
                    <span className="banner-role-note">Read-only access — ask an editor to retry.</span>
                  )}
                </div>
              )}

              {actionError && (
                <div className="inline-alert error" role="alert">
                  <AlertTriangle size={15} />
                  <span>{actionError}</span>
                </div>
              )}

              {!detail && ws.detailLoading && <LoadingBlock label="Loading workspace…" />}
              {!detail && !ws.detailLoading && ws.detailError && (
                <ErrorBlock message={ws.detailError} onRetry={() => ws.refreshDetail()} />
              )}
              {!detail && !ws.detailLoading && !ws.detailError && (
                <div className="state-block">
                  <button type="button" className="btn" onClick={() => ws.refreshDetail()}>
                    <RefreshCw size={14} /> Reload workspace
                  </button>
                </div>
              )}

              {detail && blockingJob && (
                <div className="gate-wrap">
                  <JobProgress
                    job={detail.latest_job ?? detail.active_job ?? null}
                    workspaceId={detail.id}
                    workspaceName={detail.name}
                    state={detail.state}
                    error={detail.last_error}
                    canManage={ws.canEditActive}
                    onChanged={async () => {
                      await ws.refreshDetail();
                      ws.refreshList();
                    }}
                    onRetry={detail.state === "failed" ? retry : undefined}
                    retrying={retrying}
                    retryDisabledReason={
                      detail.state === "queued" || detail.state === "running"
                        ? "An analysis is already running for this workspace."
                        : undefined
                    }
                  />
                  {detail.state === "failed" && detail.last_error && (
                    <p className="gate-hint">
                      <Info size={14} /> If retrying keeps failing, add your data again and double-check the column mapping — the
                      original file is never kept.
                    </p>
                  )}
                </div>
              )}

              {detail && !blockingJob && gateModule && <ModuleUnavailableCard moduleKey={gateModule} />}

              {detail && !blockingJob && !gateModule && (
                <div className="page-body" key={pageKey}>
                  <Outlet />
                </div>
              )}

              {detail && !blockingJob && (
                <footer className="content-foot">
                  <span>
                    {detail.kind === "demo" ? (
                      <>
                        <CheckCircle2 size={13} /> Built-in demo workspace · read-only
                      </>
                    ) : (
                      <>
                        <Database size={13} /> {detail.name} · {stateLabel(detail.state, !!detail.needs_rerun)}
                      </>
                    )}
                  </span>
                  <span>
                    <Link to="/insights" className="link-btn">
                      How the models work
                    </Link>
                  </span>
                </footer>
              )}
            </main>
          </div>
        </div>
      </div>
      <Assistant />
      <UploadWizard />
      <SettingsModal />
    </>
  );
}
