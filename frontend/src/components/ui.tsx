import type { ReactNode } from "react";
import { AlertTriangle, Inbox, Loader2, RefreshCw } from "lucide-react";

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
          <span className="chart-tip-dot" style={{ background: r.p.color ?? r.p.fill ?? r.p.stroke ?? "#2dd4bf" }} />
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

export function ErrorBlock({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="state-block error">
      <AlertTriangle size={22} />
      <div>
        <div className="state-title">Couldn't load this view</div>
        <div className="state-msg">{message}</div>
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

export function Bar({ value, color = "#2dd4bf", height = 6 }: { value: number; color?: string; height?: number }) {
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
