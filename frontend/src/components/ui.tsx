import { useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  Download,
  Inbox,
  Loader2,
  RefreshCw,
  Settings2,
  ShieldAlert,
  Upload,
} from "lucide-react";
import { useWorkspace } from "../workspace";
import { useAuth } from "../auth";
import type { ModuleKey } from "../types";

export function ChartTooltip({ active, payload, label, formatter, labelFormatter }: any) {
  if (!active || !payload || !payload.length) return null;
  const title = labelFormatter ? labelFormatter(label) : label;
  const rows = payload
    .map((p: any) => ({
      p,
      text: formatter ? formatter(p.value, p) : p.value,
    }))
    .filter((r: any) => r.text !== null && r.text !== undefined && r.text !== "");
  if (!rows.length) return null;
  return (
    <div className="chart-tip">
      {title !== undefined && <div className="chart-tip-title">{title}</div>}
      {rows.map((r: any, i: number) => (
        <div className="chart-tip-row" key={i}>
          <span className="chart-tip-dot" style={{ background: r.p.color ?? r.p.fill ?? r.p.stroke ?? "#3B9181" }} />
          <span className="chart-tip-name">{r.p.name}</span>
          <span className="chart-tip-val">{r.text}</span>
        </div>
      ))}
    </div>
  );
}

export function StatCard({
  label,
  value,
  sub,
  icon,
  accent = "teal",
  delta,
  deltaTone,
}: {
  label: string;
  value: string;
  sub?: string;
  icon?: ReactNode;
  accent?: "teal" | "indigo" | "sky" | "amber" | "rose" | "violet";
  delta?: string;
  deltaTone?: "up" | "down" | "flat";
}) {
  return (
    <div className={`stat-card accent-${accent}`}>
      <div className="stat-card-top">
        <span className="stat-card-label">{label}</span>
        {icon && <span className="stat-card-icon">{icon}</span>}
      </div>
      <div className="stat-card-value">{value}</div>
      <div className="stat-card-bottom">
        {delta && <span className={`delta ${deltaTone ?? "flat"}`}>{delta}</span>}
        {sub && <span className="stat-card-sub">{sub}</span>}
      </div>
    </div>
  );
}

export function ChartCard({
  title,
  subtitle,
  right,
  children,
  className = "",
  footer,
}: {
  title: string;
  subtitle?: string;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
  footer?: ReactNode;
}) {
  return (
    <section className={`card chart-card ${className}`}>
      <div className="card-head">
        <div>
          <h3 className="card-title">{title}</h3>
          {subtitle && <p className="card-sub">{subtitle}</p>}
        </div>
        {right && <div className="card-right">{right}</div>}
      </div>
      <div className="card-body">{children}</div>
      {footer && <div className="card-foot">{footer}</div>}
    </section>
  );
}

export function LoadingBlock({ label = "Loading analytics…" }: { label?: string }) {
  return (
    <div className="state-block">
      <Loader2 className="spin" size={22} />
      <span>{label}</span>
    </div>
  );
}

export function ErrorBlock({
  message,
  onRetry,
}: {
  message: string | { detail?: string; message?: string };
  onRetry?: () => void;
}) {
  const text = typeof message === "string" ? message : message?.detail ?? message?.message ?? "Request failed";
  return (
    <div className="state-block error">
      <AlertTriangle size={22} />
      <div>
        <div className="state-title">Couldn't load this view</div>
        <div className="state-msg">{text}</div>
      </div>
      {onRetry && (
        <button className="btn" onClick={onRetry}>
          <RefreshCw size={14} /> Retry
        </button>
      )}
    </div>
  );
}

export function EmptyBlock({ message = "No results" }: { message?: string }) {
  return (
    <div className="state-block">
      <Inbox size={20} />
      <span>{message}</span>
    </div>
  );
}

export function Pill({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "good" | "warn" | "bad" | "info" | "teal";
}) {
  return <span className={`pill pill-${tone}`}>{children}</span>;
}

export function Bar({ value, color = "#3B9181", height = 6 }: { value: number; color?: string; height?: number }) {
  return (
    <div className="mini-bar" style={{ height }}>
      <div
        className="mini-bar-fill"
        style={{ width: `${Math.max(0, Math.min(100, value))}%`, background: color }}
      />
    </div>
  );
}

export function InfoNote({ children, icon }: { children: ReactNode; icon?: ReactNode }) {
  return (
    <div className="info-note">
      {icon ?? <AlertTriangle size={15} />}
      <div>{children}</div>
    </div>
  );
}

export function SegmentDot({ color }: { color: string }) {
  return <span className="seg-dot" style={{ background: color }} />;
}

export function PageIntro({ children }: { children: ReactNode }) {
  return <p className="page-intro">{children}</p>;
}

const MODULE_TITLES: Record<string, string> = {
  overview: "Overview",
  forecast: "Demand Forecast",
  segments: "Customer Segments",
  churn_clv: "Churn & CLV",
  elasticity: "Pricing & Elasticity",
  targeting: "Campaign Targeting",
  insights: "Model Insights",
  assistant: "Pulse AI",
};

/** Friendly full-page state shown whenever a workspace cannot support a module. */
export function ModuleUnavailableCard({ moduleKey }: { moduleKey: ModuleKey }) {
  const ws = useWorkspace();
  const auth = useAuth();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const detail = ws.detail;
  const reason = ws.moduleReason(moduleKey);
  const warnings = ws.moduleWarnings(moduleKey);
  const title = MODULE_TITLES[moduleKey] ?? moduleKey;
  const isDemo = ws.activeId === "demo";
  const canRerun = !isDemo && detail?.kind !== "demo" && !!detail && !ws.listLoading && ws.canEditActive;

  const rerun = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await ws.runWorkspace(ws.activeId);
      setMsg("Analysis queued — progress will appear here.");
    } catch (e: any) {
      setMsg(e?.message ?? "Could not start the analysis.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="unavailable-wrap">
      <section className="card unavailable-card" role="status">
        <span className="unavailable-icon" aria-hidden="true">
          <ShieldAlert size={26} />
        </span>
        <div className="unavailable-kicker">{title} is not available for this dataset</div>
        <h2 className="unavailable-title">This module needs a little more from your data</h2>
        <p className="unavailable-reason">{reason}</p>
        {warnings.length > 0 && (
          <ul className="unavailable-list">
            {warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        )}
        <div className="unavailable-what">
          <strong>What still works:</strong>{" "}
          {(["overview", "forecast", "segments", "churn_clv", "elasticity", "targeting"] as ModuleKey[])
            .filter((k) => ws.moduleAvailable(k))
            .map((k) => MODULE_TITLES[k])
            .join(" · ") || "Upload a dataset to see which modules become available."}
        </div>
        {detail?.manifest && (
          <div className="unavailable-manifest" aria-label="Module availability">
            {Object.entries(detail.manifest)
              .filter(([k]) => k !== "assistant")
              .map(([k, entry]) => (
                <span key={k} className={`manifest-chip ${entry.available ? "ok" : "off"}`}>
                  <i aria-hidden="true" /> {MODULE_TITLES[k] ?? k}
                  <small>{entry.available ? "available" : "unavailable"}</small>
                </span>
              ))}
          </div>
        )}
        {msg && (
          <p className="unavailable-msg" role="status">
            {msg}
          </p>
        )}
        <div className="unavailable-actions">
          <Link to="/" className="btn">
            Go to Overview <ArrowRight size={14} />
          </Link>
          <button
            type="button"
            className="btn btn-accent"
            onClick={() => ws.openWizard()}
            disabled={!ws.canCreateWorkspace}
            title={
              ws.canCreateWorkspace
                ? "Upload a dataset or start from a sample"
                : "Your role is read-only — ask an organisation admin for editor access to add data"
            }
          >
            <Upload size={14} /> Upload another dataset
          </button>
          {canRerun && (
            <button type="button" className="btn" onClick={rerun} disabled={busy}>
              <RefreshCw size={14} className={busy ? "spin" : ""} /> {busy ? "Queuing…" : "Rerun analysis"}
            </button>
          )}
          {!isDemo && ws.canEditActive && (
            <button type="button" className="btn btn-ghost" onClick={ws.openSettings}>
              <Settings2 size={14} /> Data settings
            </button>
          )}
        </div>
        <p className="unavailable-foot">
          {auth.authRequired
            ? "Workspaces belong to your organisation and are only visible to its members. Uploading a file with the missing fields (for example customer IDs or more weeks of history) will unlock this module without affecting other workspaces."
            : "Workspaces are stored locally on this machine. Uploading a file with the missing fields (for example customer IDs or more weeks of history) will unlock this module without affecting other workspaces."}
        </p>
      </section>
    </div>
  );
}

/** Export/download button with busy + error feedback. */
export function DownloadButton({
  label,
  onDownload,
  disabled = false,
  reason,
  className = "btn btn-sm",
  icon,
  title,
}: {
  label: string;
  onDownload: () => Promise<void>;
  disabled?: boolean;
  reason?: string;
  className?: string;
  icon?: ReactNode;
  title?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const click = async () => {
    if (disabled || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onDownload();
    } catch (e: any) {
      setError(e?.message ?? "Download failed");
    } finally {
      setBusy(false);
    }
  };
  return (
    <span className="dl-wrap">
      <button
        type="button"
        className={className}
        onClick={click}
        disabled={disabled || busy}
        title={disabled ? reason ?? "Not available for this workspace" : title ?? label}
        aria-label={label}
      >
        {busy ? <Loader2 size={14} className="spin" /> : icon ?? <Download size={14} />}
        {label}
      </button>
      {disabled && reason && <span className="dl-reason">{reason}</span>}
      {error && (
        <span className="dl-error" role="alert">
          {error}
        </span>
      )}
    </span>
  );
}
