import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

const API_BASE: string = (import.meta as any).env?.VITE_API_BASE ?? "";

/* --------------------------------------------------------------------------
   Active-workspace store (kept outside React so raw helpers can use it too)
   -------------------------------------------------------------------------- */
export interface ApiWorkspaceSnapshot {
  id: string;
  versionKey: string;
  /** False while the active workspace has no ready results (queued/running/failed). */
  ready: boolean;
}

const WS_STORAGE_KEY = "rp-active-workspace";

function initialWorkspaceId(): string {
  try {
    if (typeof window !== "undefined") return window.localStorage.getItem(WS_STORAGE_KEY) || "demo";
  } catch {
    /* storage unavailable */
  }
  return "demo";
}

let snapshot: ApiWorkspaceSnapshot = { id: initialWorkspaceId(), versionKey: "", ready: true };
const storeListeners = new Set<() => void>();

export function setApiWorkspace(id: string, versionKey = "", ready = true): void {
  if (snapshot.id === id && snapshot.versionKey === versionKey && snapshot.ready === ready) return;
  snapshot = { id, versionKey, ready };
  storeListeners.forEach((fn) => fn());
}

export function getApiWorkspace(): ApiWorkspaceSnapshot {
  return snapshot;
}

function subscribeWorkspace(cb: () => void): () => void {
  storeListeners.add(cb);
  return () => storeListeners.delete(cb);
}

function useWorkspaceSnapshot(): ApiWorkspaceSnapshot {
  return useSyncExternalStore(subscribeWorkspace, getApiWorkspace, getApiWorkspace);
}

/* --------------------------------------------------------------------------
   Errors
   -------------------------------------------------------------------------- */
export class ApiError extends Error {
  status: number;
  body: any;
  detail: string;
  module?: string;
  reason?: string;
  state?: string;
  errors?: Record<string, string>;
  requiresRerun?: boolean;
  workspace?: string;

  constructor(message: string, status: number, body?: any) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body ?? {};
    this.detail = typeof this.body.detail === "string" ? this.body.detail : message;
    this.module = this.body.module;
    this.reason = this.body.reason;
    this.state = this.body.state;
    this.errors = this.body.errors;
    this.requiresRerun = this.body.requires_rerun;
    this.workspace = this.body.workspace;
  }

  get isModuleUnavailable(): boolean {
    return this.status === 409 && (this.module != null || /not available/i.test(this.detail || ""));
  }

  get isNotReady(): boolean {
    return this.status === 409 && (this.state === "queued" || this.state === "running" || this.state === "failed" || this.state === "draft" || this.state === "not_ready");
  }
}

/* --------------------------------------------------------------------------
   URL + fetch helpers
   -------------------------------------------------------------------------- */
/** Paths that are global (the workspace id is already in the path or not applicable). */
function isWorkspaceIndependent(path: string): boolean {
  return (
    path.startsWith("/api/workspaces") ||
    path.startsWith("/api/samples") ||
    path.startsWith("/api/auth") ||
    path.startsWith("/api/orgs") ||
    path.startsWith("/api/invites") ||
    path === "/api/workspaces"
  );
}

export function workspaceQuery(path: string, wsId?: string | null): string {
  if (wsId === null) return path;
  if (isWorkspaceIndependent(path)) return path;
  if (/[?&]workspace=/.test(path)) return path;
  const id = wsId ?? getApiWorkspace().id;
  if (!id) return path;
  return `${path}${path.includes("?") ? "&" : "?"}workspace=${encodeURIComponent(id)}`;
}

function scopedPath(path: string, opts?: RequestOptions): string {
  if (opts && "workspace" in opts) return workspaceQuery(path, opts.workspace);
  return workspaceQuery(path);
}

export interface RequestOptions {
  /** Override workspace id, or pass null to skip the workspace query parameter. */
  workspace?: string | null;
  method?: string;
  body?: unknown;
  formData?: FormData;
  signal?: AbortSignal;
}

async function parse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let body: any = null;
    let detail = res.statusText || `Request failed (${res.status})`;
    try {
      body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
      else if (body?.detail != null) detail = JSON.stringify(body.detail);
      else if (typeof body?.message === "string") detail = body.message;
    } catch {
      /* ignore non-JSON error body */
    }
    throw new ApiError(detail, res.status, body);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/* --------------------------------------------------------------------------
   Hosted session refresh (single-flight)
   The access cookie is short-lived; when an API call answers 401 we try the
   refresh cookie once and replay the original request. Auth endpoints are
   excluded so login/reset failures are never masked or retried.
   -------------------------------------------------------------------------- */
let refreshPromise: Promise<boolean> | null = null;

async function tryRefreshSession(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const res = await fetch(`${API_BASE}/api/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: "{}",
          credentials: "include",
        });
        return res.ok;
      } catch {
        return false;
      } finally {
        refreshPromise = null;
      }
    })();
  }
  return refreshPromise;
}

async function fetchWithRefresh(url: string, init: RequestInit, allowRefresh: boolean): Promise<Response> {
  let res = await fetch(url, init);
  if (res.status === 401 && allowRefresh && !init.signal?.aborted) {
    if (await tryRefreshSession()) {
      res = await fetch(url, init);
    }
  }
  return res;
}

export async function apiRequest<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const url = `${API_BASE}${scopedPath(path, opts)}`;
  const headers: Record<string, string> = {};
  let body: BodyInit | undefined;
  if (opts.formData) {
    body = opts.formData;
  } else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const res = await fetchWithRefresh(
    url,
    {
      method: opts.method ?? (opts.body !== undefined || opts.formData ? "POST" : "GET"),
      headers,
      body,
      // Send the HttpOnly session cookie on same-origin and cross-origin (VITE_API_BASE) requests.
      credentials: "include",
      signal: opts.signal,
    },
    !path.startsWith("/api/auth/"),
  );
  return parse<T>(res);
}

export async function apiGet<T>(path: string, signal?: AbortSignal, opts?: RequestOptions): Promise<T> {
  return apiRequest<T>(path, { ...(opts ?? {}), method: "GET", signal });
}

export async function apiPost<T>(path: string, body: unknown, signal?: AbortSignal, opts?: RequestOptions): Promise<T> {
  return apiRequest<T>(path, { ...(opts ?? {}), method: "POST", body, signal });
}

export async function apiPatch<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  return apiRequest<T>(path, { method: "PATCH", body, signal });
}

export async function apiDelete(path: string, signal?: AbortSignal): Promise<void> {
  await apiRequest<void>(path, { method: "DELETE", signal });
}

/** Multipart upload helper (no Content-Type header so the browser sets the boundary). */
export async function apiUpload<T>(path: string, formData: FormData, signal?: AbortSignal): Promise<T> {
  return apiRequest<T>(path, { method: "POST", formData, signal, workspace: null });
}

/* --------------------------------------------------------------------------
   Downloads (CSV / PDF)
   -------------------------------------------------------------------------- */
export interface DownloadResult {
  blob: Blob;
  filename: string;
  contentType: string;
}

function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const star = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (star) {
    try {
      return decodeURIComponent(star[1].trim().replace(/^"|"$/g, ""));
    } catch {
      /* fall through */
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header);
  return plain ? plain[1].trim() : fallback;
}

export async function downloadRequest(
  path: string,
  opts: { method?: "GET" | "POST"; body?: unknown; workspace?: string | null } = {},
): Promise<DownloadResult> {
  const url = `${API_BASE}${scopedPath(path, { workspace: opts.workspace })}`;
  const hasBody = opts.body !== undefined;
  const res = await fetchWithRefresh(
    url,
    {
      method: opts.method ?? (hasBody ? "POST" : "GET"),
      headers: hasBody ? { "Content-Type": "application/json" } : undefined,
      body: hasBody ? JSON.stringify(opts.body) : undefined,
      credentials: "include",
    },
    !path.startsWith("/api/auth/"),
  );
  if (!res.ok) {
    let body: any = null;
    let detail = res.statusText || `Download failed (${res.status})`;
    try {
      body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* ignore */
    }
    throw new ApiError(detail, res.status, body);
  }
  const blob = await res.blob();
  const filename = filenameFromDisposition(res.headers.get("Content-Disposition"), "retailpulse-download");
  return { blob, filename, contentType: res.headers.get("Content-Type") || blob.type };
}

/** Fetch a file and trigger a browser download. */
export async function downloadFile(path: string, opts: { method?: "GET" | "POST"; body?: unknown; workspace?: string | null; fallbackName?: string } = {}): Promise<void> {
  const { blob, filename } = await downloadRequest(path, opts);
  const objectUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = objectUrl;
  a.download = filename || opts.fallbackName || "retailpulse-download";
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 4000);
}

/** URL for opening a GET download in a new tab (e.g. PDF preview). */
export function downloadUrl(path: string, opts: { workspace?: string | null } = {}): string {
  return `${API_BASE}${scopedPath(path, { workspace: opts.workspace })}`;
}

/* --------------------------------------------------------------------------
   React hooks
   -------------------------------------------------------------------------- */
export function useApi<T>(path: string | null, opts?: { workspace?: string | null; refreshKey?: string | number }) {
  const snap = useWorkspaceSnapshot();
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState<boolean>(!!path);
  const [error, setError] = useState<ApiError | string | null>(null);
  const [nonce, setNonce] = useState(0);
  const lastOwnerRef = useRef<string>(snap.id);
  const explicitScope = !!(opts && "workspace" in opts);
  const owner = explicitScope ? String(opts!.workspace ?? "global") : snap.id;
  /* A workspace that is queued/running has no results yet. Skip page fetches so a
     page that is mid-unmount never requests module endpoints for the next workspace
     (which would answer 409 and log a console error). */
  const blocked = !explicitScope && !snap.ready;
  const refreshKey = opts?.refreshKey;

  useEffect(() => {
    if (!path) {
      setData(null);
      setLoading(false);
      setError(null);
      return;
    }
    // Never show another workspace's data while the new request is in flight.
    if (lastOwnerRef.current !== owner) {
      lastOwnerRef.current = owner;
      setData(null);
    }
    if (blocked) {
      setData(null);
      setLoading(true);
      setError(null);
      return;
    }
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    apiGet<T>(path, ctrl.signal, opts && "workspace" in opts ? { workspace: opts.workspace } : undefined)
      .then((d) => {
        if (ctrl.signal.aborted) return;
        setData(d);
        setLoading(false);
      })
      .catch((e: any) => {
        if (e?.name === "AbortError") return;
        setError(e instanceof ApiError ? e : (e?.message ?? "Request failed"));
        setLoading(false);
      });
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, owner, blocked, snap.versionKey, nonce, refreshKey]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { data, loading, error, reload };
}

export function usePost<TReq, TRes>(path: string) {
  const [data, setData] = useState<TRes | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | string | null>(null);
  const ctrlRef = useRef<AbortController | null>(null);

  const run = useCallback(
    (body: TReq) => {
      ctrlRef.current?.abort();
      const ctrl = new AbortController();
      ctrlRef.current = ctrl;
      setLoading(true);
      setError(null);
      apiPost<TRes>(path, body, ctrl.signal)
        .then((d) => {
          if (ctrl.signal.aborted) return;
          setData(d);
          setLoading(false);
        })
        .catch((e: any) => {
          if (e?.name === "AbortError") return;
          setError(e instanceof ApiError ? e : (e?.message ?? "Request failed"));
          setLoading(false);
        });
    },
    [path],
  );

  return { data, loading, error, run };
}

/** Poll a job until it reaches a terminal state or the signal is aborted. */
export async function pollJob(workspaceId: string, jobId: string, signal?: AbortSignal, intervalMs = 1500): Promise<import("./types").JobInfo> {
  const path = `/api/workspaces/${encodeURIComponent(workspaceId)}/jobs/${encodeURIComponent(jobId)}`;
  // eslint-disable-next-line no-constant-condition
  while (true) {
    const job = await apiGet<import("./types").JobInfo>(path, signal);
    if (job.state === "succeeded" || job.state === "failed" || job.state === "cancelled") return job;
    await new Promise<void>((resolve, reject) => {
      const t = window.setTimeout(resolve, intervalMs);
      if (signal) {
        if (signal.aborted) {
          window.clearTimeout(t);
          const err = new DOMException("Aborted", "AbortError");
          reject(err);
          return;
        }
        signal.addEventListener(
          "abort",
          () => {
            window.clearTimeout(t);
            reject(new DOMException("Aborted", "AbortError"));
          },
          { once: true },
        );
      }
    });
  }
}
