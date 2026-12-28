import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { ChangeEvent, ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { AlertCircle, ArrowUp, Database, KeyRound, Plus, RefreshCw, ShieldAlert, Upload, X } from "lucide-react";
import { apiGet, apiPost } from "../api";
import { useWorkspace } from "../workspace";
import type { ModuleKey } from "../types";

type Role = "user" | "assistant";
type ChatMessage = { role: Role; content: string };

type AssistantStatus = {
  configured: boolean;
  config_file?: string;
  config_path: string;
  reason: string | null;
  workspace?: {
    id: string;
    name: string;
    state: string;
    modules?: Record<string, boolean>;
  };
};

type ChatResponse = { reply: string };

const STORAGE_KEY = "rp-assistant-chat-v1";

const PAGE_MODULE: Record<string, ModuleKey | ModuleKey[]> = {
  "/": "overview",
  "/forecast": "forecast",
  "/segments": "segments",
  "/churn-clv": "churn_clv",
  "/simulator": ["elasticity", "targeting"],
  "/insights": "insights",
};

const FALLBACK_SUGGESTIONS = [
  "Which modules are available in this workspace?",
  "What data do I need for this module?",
  "How do I upload or map my own data?",
  "What are the biggest data-quality issues?",
];

/* Pulse mark: a single continuous ribbon drawn as a "P", with a cyan-to-indigo sheen. */
function PulseMark({ className }: { className?: string }) {
  const rawId = useId();
  const gradId = `pulse-${rawId.replace(/[^a-zA-Z0-9_-]/g, "")}`;
  return (
    <svg className={className} viewBox="0 0 40 40" fill="none" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={gradId} x1="11" y1="6.4" x2="29.5" y2="32.6" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#8BEFFF" />
          <stop offset="0.34" stopColor="#3FA9FF" />
          <stop offset="0.68" stopColor="#3F6BFF" />
          <stop offset="1" stopColor="#7360FF" />
        </linearGradient>
      </defs>
      <path
        d="M9.7 32.5C11.85 27.7 12.5 22.7 12.5 17.1V12.1C12.5 8.6 15.1 6.9 18.7 6.9H21.4C28.1 6.9 32.5 11.1 32.5 17C32.5 23 28.2 26.8 21.5 26.8H13.3"
        stroke={`url(#${gradId})`}
        strokeWidth="3.7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

const SUGGESTIONS: Record<string, string[]> = {
  "/": [
    "What are the top 3 things to act on?",
    "Which categories drive the most revenue?",
    "Where is churn risk concentrated?",
    "How accurate is the demand forecast?",
  ],
  "/forecast": [
    "What does the next 8 weeks look like?",
    "Which category has the weakest forecast?",
    "How accurate was the backtest?",
    "What drives weekly demand?",
  ],
  "/segments": [
    "Summarise the customer segments",
    "Which segment deserves the most investment?",
    "How should we treat At Risk customers?",
    "What does the silhouette score mean here?",
  ],
  "/churn-clv": [
    "Which customers should we win back first?",
    "How reliable is the churn model?",
    "Which risk band holds the most value?",
    "What drives churn risk?",
  ],
  "/simulator": [
    "Which categories should we raise prices on?",
    "Is a 20% discount a good idea?",
    "How should we plan a winback campaign?",
    "What are the simulator's limits?",
  ],
  "/insights": [
    "How was the forecast built?",
    "How were the elasticities estimated?",
    "What are the model limitations?",
    "Why these models over the baselines?",
  ],
};

function storageKey(workspaceId: string): string {
  return `${STORAGE_KEY}:${workspaceId || "demo"}`;
}

function loadStored(workspaceId: string): ChatMessage[] {
  try {
    const raw = sessionStorage.getItem(storageKey(workspaceId));
    if (!raw) return [];
    const arr = JSON.parse(raw);
    if (!Array.isArray(arr)) return [];
    return arr
      .filter((m: any) => m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string")
      .slice(-24);
  } catch {
    return [];
  }
}

/* Lightweight markdown-ish renderer: bold, inline code, bullet/numbered lists, headings. */
function renderInline(text: string, keyBase: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const re = /(\*\*[^*\n]+\*\*|`[^`\n]+`)/g;
  let last = 0;
  let idx = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) nodes.push(text.slice(last, m.index));
    const tok = m[0];
    if (tok.startsWith("**")) {
      nodes.push(<strong key={`${keyBase}-${idx++}`}>{tok.slice(2, -2)}</strong>);
    } else {
      nodes.push(<code key={`${keyBase}-${idx++}`}>{tok.slice(1, -1)}</code>);
    }
    last = m.index + tok.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

function RichText({ text }: { text: string }) {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let kind: "ul" | "ol" | null = null;
  let items: string[] = [];
  let blockIndex = 0;

  const pushList = () => {
    if (!kind) return;
    const key = `b${blockIndex++}`;
    const lis = items.map((it, i) => <li key={i}>{renderInline(it, `${key}-${i}`)}</li>);
    blocks.push(kind === "ul" ? <ul key={key}>{lis}</ul> : <ol key={key}>{lis}</ol>);
    kind = null;
    items = [];
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      pushList();
      continue;
    }
    const ul = trimmed.match(/^[-*•]\s+(.*)$/);
    if (ul) {
      if (kind !== "ul") {
        pushList();
        kind = "ul";
      }
      items.push(ul[1]);
      continue;
    }
    const ol = trimmed.match(/^\d+[.)]\s+(.*)$/);
    if (ol) {
      if (kind !== "ol") {
        pushList();
        kind = "ol";
      }
      items.push(ol[1]);
      continue;
    }
    pushList();
    const key = `b${blockIndex++}`;
    const h = trimmed.match(/^#{1,4}\s+(.*)$/);
    if (h) {
      blocks.push(
        <div className="ai-h" key={key}>
          {renderInline(h[1], key)}
        </div>,
      );
    } else {
      blocks.push(<p key={key}>{renderInline(trimmed, key)}</p>);
    }
  }
  pushList();
  return <>{blocks}</>;
}

export default function Assistant() {
  const loc = useLocation();
  const ws = useWorkspace();
  const workspaceId = ws.activeId;
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>(() => loadStored(workspaceId));
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<AssistantStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  const wsName = ws.detail?.name ?? ws.activeSummary?.name ?? (workspaceId === "demo" ? "UCI Online Retail II" : workspaceId);
  const wsState = ws.detail?.state ?? ws.activeSummary?.state;
  const horizon = ws.detail?.config?.forecast_horizon_weeks ?? 8;

  const pageModule = PAGE_MODULE[loc.pathname] ?? "overview";
  const moduleOn = useMemo(() => {
    if (!ws.detail) return false;
    if (Array.isArray(pageModule)) return pageModule.some((k) => ws.moduleAvailable(k));
    return ws.moduleAvailable(pageModule);
  }, [ws, pageModule]);
  const assistantOn = !!ws.detail && ws.moduleAvailable("assistant");

  const suggestions = useMemo(() => {
    const base = SUGGESTIONS[loc.pathname] ?? SUGGESTIONS["/"];
    if (!moduleOn) return FALLBACK_SUGGESTIONS;
    return base.map((s) =>
      loc.pathname === "/forecast" ? s.replace("next 8 weeks", `next ${horizon} weeks`) : s,
    );
  }, [loc.pathname, moduleOn, horizon]);

  const configured = !!status?.configured;
  const workspaceReady = assistantOn;
  const statusText = statusError
    ? "Assistant service unreachable"
    : status
      ? configured
        ? workspaceReady
          ? "Grounded in this workspace"
          : "Dataset not ready for AI"
        : "Not configured yet"
      : "Connecting...";

  /* Keep a separate, per-workspace chat thread so answers never leak across datasets. */
  useEffect(() => {
    setMessages(loadStored(workspaceId));
    setError(null);
    setStatus(null);
  }, [workspaceId]);

  useEffect(() => {
    try {
      sessionStorage.setItem(storageKey(workspaceId), JSON.stringify(messages.slice(-24)));
    } catch {
      /* storage unavailable */
    }
  }, [messages, workspaceId]);

  const loadStatus = useCallback(async () => {
    setStatusLoading(true);
    try {
      const s = await apiGet<AssistantStatus>("/api/assistant/status", undefined, { workspace: workspaceId });
      setStatus(s);
      setStatusError(null);
    } catch (e: any) {
      setStatusError(e?.message ?? "Could not reach the assistant service.");
    } finally {
      setStatusLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    if (open) loadStatus();
  }, [open, loadStatus]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  // Focus the input on desktop when ready; skip on small screens so the keyboard doesn't pop up.
  useEffect(() => {
    if (!open || !configured) return;
    if (typeof window === "undefined" || !window.matchMedia("(min-width: 620px)").matches) return;
    const t = window.setTimeout(() => inputRef.current?.focus({ preventScroll: true }), 120);
    return () => window.clearTimeout(t);
  }, [open, configured]);

  useEffect(() => {
    if (!open) return;
    const el = bodyRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, sending, error, open]);

  const run = useCallback(
    async (history: ChatMessage[]) => {
      if (sending) return;
      setMessages(history);
      setError(null);
      setSending(true);
      try {
        const res = await apiPost<ChatResponse>("/api/assistant/chat", {
          messages: history.slice(-16),
          page: loc.pathname,
          workspace: workspaceId,
        });
        setMessages([...history, { role: "assistant", content: res.reply }]);
      } catch (e: any) {
        setError(e?.message ?? "Something went wrong. Please try again.");
        loadStatus();
      } finally {
        setSending(false);
      }
    },
    [loc.pathname, loadStatus, sending, workspaceId],
  );

  const send = (text?: string) => {
    const content = (text ?? input).trim();
    if (!content || sending) return;
    setInput("");
    if (inputRef.current) inputRef.current.style.height = "auto";
    const next: ChatMessage[] = [...messages, { role: "user", content }];
    run(next.slice(-16));
  };

  const clearChat = () => {
    if (sending) return;
    setMessages([]);
    setError(null);
    setInput("");
    try {
      sessionStorage.removeItem(storageKey(workspaceId));
    } catch {
      /* ignore */
    }
  };

  const onInputChange = (e: ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    const el = e.target;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 112)}px`;
  };

  const canRetry = !!error && !sending && messages.length > 0 && messages[messages.length - 1].role === "user";

  return (
    <>
      <button
        type="button"
        className={`ai-launcher ${open ? "open" : ""}`}
        onClick={() => setOpen((o) => !o)}
        aria-label={open ? "Close Pulse AI assistant" : "Open Pulse AI assistant"}
        aria-expanded={open}
        aria-controls="pulse-ai-panel"
        title="Ask Pulse AI"
      >
        {open ? <X size={21} strokeWidth={2.2} /> : <PulseMark className="ai-launcher-mark" />}
      </button>

      <section
        id="pulse-ai-panel"
        className={`ai-panel ${open ? "open" : ""}`}
        role="dialog"
        aria-label="Pulse AI assistant"
        aria-hidden={!open}
      >
        <header className="ai-head">
          <span className="ai-orb" aria-hidden="true">
            <PulseMark className="ai-orb-mark" />
          </span>
          <div className="ai-head-text">
            <strong>Pulse AI</strong>
            <span className="ai-head-sub">
              <i className={`ai-status-dot ${configured ? "on" : "off"}`} aria-hidden="true" />
              {statusText}
            </span>
          </div>
          {messages.length > 0 && (
            <button
              type="button"
              className="ai-icon-btn"
              onClick={clearChat}
              aria-label="New chat"
              title="New chat"
              disabled={sending}
            >
              <Plus size={16} />
            </button>
          )}
          <button
            type="button"
            className="ai-icon-btn"
            onClick={() => setOpen(false)}
            aria-label="Close assistant"
            title="Close"
          >
            <X size={17} />
          </button>
        </header>

        <div className="ai-scope" title="Pulse AI answers only from this workspace's dataset summary">
          <Database size={12} aria-hidden="true" />
          <span className="ai-scope-label">Workspace</span>
          <strong className="ai-scope-name">{wsName}</strong>
          {workspaceReady ? (
            <span className="ai-scope-pill ok">in scope</span>
          ) : (
            <span className="ai-scope-pill off">{wsState === "queued" || wsState === "running" ? "analysis running" : "not ready"}</span>
          )}
        </div>

        {!status && !statusError ? (
          <div className="ai-body">
            <div className="ai-loading" aria-label="Checking assistant setup">
              <i />
              <i />
              <i />
            </div>
          </div>
        ) : statusError && !status ? (
          <div className="ai-body">
            <div className="ai-setup">
              <span className="ai-setup-icon alert" aria-hidden="true">
                <AlertCircle size={22} />
              </span>
              <h3>Assistant service unavailable</h3>
              <p>{statusError}</p>
              <button type="button" className="btn btn-accent" onClick={loadStatus} disabled={statusLoading}>
                <RefreshCw size={14} className={statusLoading ? "ai-spin" : ""} /> Try again
              </button>
            </div>
          </div>
        ) : !configured ? (
          <div className="ai-body">
            <div className="ai-setup">
              <span className="ai-setup-icon" aria-hidden="true">
                <KeyRound size={22} />
              </span>
              <h3>Add your model API key</h3>
              <p>
                Open this file, paste your key after <code>AI_API_KEY=</code>, and save it. Then press check — no restart
                needed.
              </p>
              <code className="ai-path" title="Click to select the path">
                {status?.config_path ?? ".env"}
              </code>
              {status?.reason && <p className="ai-setup-note">{status.reason}</p>}
              <button type="button" className="btn btn-accent" onClick={loadStatus} disabled={statusLoading}>
                <RefreshCw size={14} className={statusLoading ? "ai-spin" : ""} />{" "}
                {statusLoading ? "Checking..." : "Check again"}
              </button>
              <p className="ai-setup-foot">
                Works with OpenAI, Anthropic Claude, Google Gemini, OpenRouter, Groq or a local Ollama model — choose the
                provider inside the file.
              </p>
            </div>
          </div>
        ) : !workspaceReady ? (
          <div className="ai-body">
            <div className="ai-setup">
              <span className="ai-setup-icon alert" aria-hidden="true">
                <ShieldAlert size={22} />
              </span>
              <h3>Pulse AI isn't available for this workspace yet</h3>
              <p>{ws.detail ? ws.moduleReason("assistant") : "This workspace is still loading."}</p>
              <div className="ai-setup-actions">
                <button
                  type="button"
                  className="btn btn-accent"
                  onClick={() => {
                    setOpen(false);
                    ws.openWizard();
                  }}
                >
                  <Upload size={14} /> Add your data
                </button>
                {workspaceId !== "demo" && (
                  <button
                    type="button"
                    className="btn"
                    onClick={() => ws.selectWorkspace("demo")}
                  >
                    Switch to demo workspace
                  </button>
                )}
              </div>
              <p className="ai-setup-foot">
                Pulse AI answers only from the active workspace. Each workspace has its own assistant scope, so answers never mix
                datasets.
              </p>
            </div>
          </div>
        ) : (
          <>
            <div className="ai-body" ref={bodyRef}>
              {messages.length === 0 && !sending && (
                <div className="ai-empty">
                  <span className="ai-empty-orb" aria-hidden="true">
                    <PulseMark className="ai-empty-mark" />
                  </span>
                  <h3>Ask about {wsName}</h3>
                  <p>
                    I can see this workspace's KPIs, forecasts, segments, churn risk, CLV and price elasticities. Every answer is
                    grounded in its trained models.
                  </p>
                  <p className="ai-privacy">
                    Pulse AI receives an aggregated dataset summary for <strong>{wsName}</strong> — never raw rows or customer
                    records. Unavailable modules are flagged in answers.
                  </p>
                  <div className="ai-suggest">
                    {suggestions.map((s) => (
                      <button type="button" key={s} onClick={() => send(s)}>
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {messages.map((m, i) => (
                <div className={`ai-msg ${m.role}`} key={i}>
                  {m.role === "assistant" && (
                    <span className="ai-avatar" aria-hidden="true">
                      <PulseMark className="ai-avatar-mark" />
                    </span>
                  )}
                  <div className="ai-bubble">{m.role === "assistant" ? <RichText text={m.content} /> : m.content}</div>
                </div>
              ))}

              {sending && (
                <div className="ai-msg assistant">
                  <span className="ai-avatar" aria-hidden="true">
                    <PulseMark className="ai-avatar-mark" />
                  </span>
                  <div className="ai-bubble">
                    <span className="ai-typing" aria-label="Pulse AI is thinking">
                      <i />
                      <i />
                      <i />
                    </span>
                  </div>
                </div>
              )}

              {error && (
                <div className="ai-error" role="alert">
                  <AlertCircle size={15} style={{ flex: "none", marginTop: 1 }} />
                  <span>{error}</span>
                  {canRetry && (
                    <button type="button" onClick={() => run(messages.slice(-16))}>
                      Retry
                    </button>
                  )}
                </div>
              )}
            </div>

            <form
              className="ai-form"
              onSubmit={(e) => {
                e.preventDefault();
                send();
              }}
            >
              <textarea
                ref={inputRef}
                rows={1}
                value={input}
                onChange={onInputChange}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    send();
                  }
                }}
                placeholder={messages.length === 0 ? "Ask anything about your retail data..." : "Ask a follow-up..."}
                maxLength={4000}
                aria-label="Message Pulse AI"
              />
              <button type="submit" className="ai-send" disabled={!input.trim() || sending} aria-label="Send message" title="Send (Enter)">
                <ArrowUp size={17} strokeWidth={2.4} />
              </button>
            </form>
            <div className="ai-foot">
              Grounded in {wsName} · dataset summary only, never raw rows · verify important decisions
            </div>
          </>
        )}
      </section>
    </>
  );
}
