import { useEffect, useId, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  CircleAlert,
  Database,
  Loader2,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Sparkles,
  Upload,
} from "lucide-react";
import { useWorkspace } from "../workspace";
import { roleLabel, useAuth } from "../auth";
import type { ModuleKey, WorkspaceState, WorkspaceSummary } from "../types";

export function stateLabel(state: WorkspaceState | string | undefined, needsRerun = false): string {
  if (needsRerun) return "Rerun needed";
  switch (state) {
    case "ready":
      return "Ready";
    case "ready_with_warnings":
      return "Ready · warnings";
    case "queued":
      return "Queued";
    case "running":
      return "Running";
    case "failed":
      return "Failed";
    case "draft":
      return "Draft";
    default:
      return state || "Draft";
  }
}

export function stateTone(state: WorkspaceState | string | undefined, needsRerun = false): "good" | "warn" | "bad" | "info" | "neutral" {
  if (needsRerun) return "warn";
  if (state === "ready") return "good";
  if (state === "ready_with_warnings") return "warn";
  if (state === "failed") return "bad";
  if (state === "queued" || state === "running") return "info";
  return "neutral";
}

function kindLabel(kind: WorkspaceSummary["kind"]): string {
  if (kind === "demo") return "Demo";
  if (kind === "sample") return "Sample";
  return "Uploaded";
}

function moduleCount(w: WorkspaceSummary): { on: number; total: number } {
  const keys: ModuleKey[] = ["overview", "forecast", "segments", "churn_clv", "elasticity", "targeting", "insights"];
  const total = keys.length;
  const on = keys.filter((k) => !!w.modules_summary?.[k]).length;
  return { on, total };
}

export default function WorkspaceSwitcher() {
  const ws = useWorkspace();
  const auth = useAuth();
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const btnRef = useRef<HTMLButtonElement | null>(null);
  const panelId = useId();
  const active = ws.detail && ws.detail.id === ws.activeId ? ws.detail : ws.activeSummary;
  const state = active?.state;
  const needsRerun = !!active?.needs_rerun;
  const busy = state === "queued" || state === "running";

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        btnRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const choose = (id: string) => {
    setOpen(false);
    ws.selectWorkspace(id);
  };

  const activeIsDemo = !!active && (active.readonly || active.kind === "demo" || active.id === "demo");
  const settingsTitle = activeIsDemo
    ? "The built-in demo workspace is read-only"
    : !ws.canEditActive
      ? `Your role (${roleLabel(ws.activeRole)}) cannot change workspace settings`
      : "Workspace settings";

  return (
    <div className={`ws-switch ${open ? "open" : ""}`} ref={wrapRef}>
      <button
        type="button"
        ref={btnRef}
        className="ws-switch-btn"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={panelId}
        title="Switch workspace"
      >
        <span className={`ws-kind-dot kind-${active?.kind ?? "demo"}`} aria-hidden="true">
          {busy ? <Loader2 size={12} className="spin" /> : active?.kind === "demo" ? <Database size={12} /> : <Sparkles size={12} />}
        </span>
        <span className="ws-switch-text">
          <span className="ws-switch-name">{active ? active.name : ws.activeId === "demo" ? "Demo workspace" : "Loading workspace…"}</span>
          <span className={`ws-switch-state tone-${stateTone(state, needsRerun)}`}>
            {stateLabel(state, needsRerun)}
            {active?.kind && active.kind !== "demo" ? ` · ${kindLabel(active.kind)}` : " · Read-only"}
          </span>
        </span>
        <ChevronDown size={15} className="ws-switch-chev" aria-hidden="true" />
      </button>

      {open && (
        <div className="ws-pop" id={panelId} role="dialog" aria-label="Workspaces">
          <div className="ws-pop-head">
            <div>
              <strong>Workspaces</strong>
              <span>
                {auth.authRequired
                  ? `${ws.workspaces.length} available to your account`
                  : `${ws.workspaces.length} saved on this machine`}
              </span>
            </div>
            <button
              type="button"
              className="icon-btn icon-btn-sm"
              onClick={() => ws.refreshList()}
              aria-label="Refresh workspaces"
              title="Refresh workspaces"
            >
              <RefreshCw size={14} />
            </button>
          </div>

          <ul className="ws-list" role="list">
            {ws.listError && (
              <li className="ws-pop-error" role="alert">
                <CircleAlert size={14} /> {ws.listError}
              </li>
            )}
            {ws.listLoading && ws.workspaces.length === 0 && (
              <li className="ws-pop-empty">
                <Loader2 size={14} className="spin" /> Loading workspaces…
              </li>
            )}
            {ws.workspaces.map((w) => {
              const isActive = w.id === ws.activeId;
              const mc = moduleCount(w);
              const wBusy = w.state === "queued" || w.state === "running";
              return (
                <li key={w.id}>
                  <button
                    type="button"
                    className={`ws-item ${isActive ? "active" : ""}`}
                    onClick={() => choose(w.id)}
                    aria-current={isActive ? "true" : undefined}
                  >
                    <span className={`ws-kind-dot kind-${w.kind}`} aria-hidden="true">
                      {wBusy ? <Loader2 size={12} className="spin" /> : w.kind === "demo" ? <Database size={12} /> : <Sparkles size={12} />}
                    </span>
                    <span className="ws-item-main">
                      <span className="ws-item-name">
                        {w.name}
                        {w.readonly && <ShieldCheck size={12} className="ws-ro" aria-label="Read-only" />}
                      </span>
                      <span className="ws-item-meta">
                        <span className={`tone-${stateTone(w.state, !!w.needs_rerun)}`}>{stateLabel(w.state, !!w.needs_rerun)}</span>
                        <span>· {kindLabel(w.kind)}</span>
                        <span>· {mc.on}/{mc.total} modules</span>
                        {w.role && (
                          <span className={`ws-role-chip role-${String(w.role).toLowerCase()}`} title={`Your role on this workspace: ${roleLabel(w.role)}`}>
                            · {roleLabel(w.role)}
                          </span>
                        )}
                      </span>
                    </span>
                    {isActive && <Check size={15} className="ws-item-check" aria-hidden="true" />}
                  </button>
                </li>
              );
            })}
          </ul>

          <div className="ws-pop-actions">
            <button
              type="button"
              className="btn btn-accent btn-sm ws-pop-primary"
              onClick={() => {
                setOpen(false);
                ws.openWizard();
              }}
              disabled={!ws.canCreateWorkspace}
              title={
                ws.canCreateWorkspace
                  ? "Upload a dataset or start from a sample"
                  : "Your role is read-only — ask an organisation admin for editor access to add data"
              }
            >
              <Upload size={14} /> Add your data
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                setOpen(false);
                ws.openSettings();
              }}
              disabled={activeIsDemo || !ws.canEditActive}
              title={settingsTitle}
            >
              <Settings2 size={14} /> Settings
            </button>
          </div>
          <p className="ws-pop-foot">
            {auth.authRequired
              ? "Workspaces are only visible to members of their organisation, and your role decides what you can change. The built-in demo stays public and read-only."
              : "Each workspace keeps its own uploads, settings and trained results. The built-in demo stays available and unchanged."}
          </p>
        </div>
      )}
    </div>
  );
}
