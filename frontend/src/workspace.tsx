import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, apiDelete, apiGet, apiPatch, apiPost, getApiWorkspace, setApiWorkspace } from "./api";
import { roleAtLeast, roleLabel, useAuth } from "./auth";
import { setActiveCurrency } from "./format";
import type { JobInfo, ModuleKey, WorkspaceDetail, WorkspaceSummary } from "./types";

const READ_ONLY_ADD_NOTICE =
  "Your account has read-only access. Ask an organisation admin to upgrade your role to editor before adding or changing data.";

const STORAGE_KEY = "rp-active-workspace";

const MODULE_FALLBACK: Record<ModuleKey, string> = {
  overview: "Overview needs at least one valid sales line after cleaning.",
  forecast: "Demand Forecast needs enough sales history to train and backtest a weekly model.",
  segments: "Customer Segments needs a customer ID column and enough identified customers to cluster.",
  churn_clv: "Churn & CLV needs a customer ID column with enough purchase history to model churn and future spend.",
  elasticity: "Pricing & Elasticity needs products with repeated observations and some price variation.",
  targeting: "Campaign Targeting needs both churn/CLV scores and customer segments.",
  insights: "Model Insights needs at least one completed analysis.",
  assistant: "Pulse AI needs a completed analysis to ground its answers.",
};

export function versionKeyOf(d?: WorkspaceDetail | null): string {
  if (!d) return "";
  return `${d.active_version ?? ""}|${d.state}|${(d as any).trained_at ?? ""}|${d.needs_rerun ? "1" : "0"}|${d.currency ?? ""}`;
}

function persistActive(id: string) {
  try {
    if (typeof window !== "undefined") window.localStorage.setItem(STORAGE_KEY, id);
  } catch {
    /* storage unavailable */
  }
}

export interface UploadCreatePayload {
  upload_id: string;
  name?: string;
  mapping: Record<string, string | null>;
  config: Record<string, any>;
  date_format: string;
  sheet_name?: string | null;
}

export interface WorkspaceContextValue {
  workspaces: WorkspaceSummary[];
  listLoading: boolean;
  listError: string | null;
  activeId: string;
  activeSummary: WorkspaceSummary | null;
  detail: WorkspaceDetail | null;
  detailLoading: boolean;
  detailError: string | null;
  notice: string | null;
  clearNotice: () => void;
  setNotice: (msg: string | null) => void;
  moduleAvailable: (key: ModuleKey) => boolean;
  moduleReason: (key: ModuleKey) => string;
  moduleWarnings: (key: ModuleKey) => string[];
  refreshList: () => Promise<WorkspaceSummary[]>;
  refreshDetail: () => Promise<WorkspaceDetail | null>;
  selectWorkspace: (id: string) => void;
  removeWorkspace: (id: string) => Promise<void>;
  patchWorkspace: (id: string, patch: Record<string, any>) => Promise<WorkspaceDetail>;
  runWorkspace: (id: string, config?: Record<string, any>) => Promise<{ job_id: string } & Record<string, any>>;
  createWorkspaceFromUpload: (payload: UploadCreatePayload) => Promise<{ workspace: WorkspaceDetail; job_id: string; job?: JobInfo }>;
  createSampleWorkspace: (sampleId: string) => Promise<{ workspace: WorkspaceDetail; job_id: string; job?: JobInfo }>;
  wizardOpen: boolean;
  wizardSampleId: string | null;
  openWizard: (opts?: { sampleId?: string | null }) => void;
  closeWizard: () => void;
  settingsOpen: boolean;
  openSettings: () => void;
  closeSettings: () => void;
  /* ---- Phase 2 permissions (UI hints; the backend enforces every rule) ---- */
  /** The signed-in user's role on the active workspace (local mode = "owner"). */
  activeRole: string | null;
  /** True when the user may create workspaces (editor or higher in any organisation). */
  canCreateWorkspace: boolean;
  /** True when the user may change settings / rerun the active workspace. */
  canEditActive: boolean;
  /** True when the user may delete the active workspace (owner only). */
  canDeleteActive: boolean;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error("useWorkspace must be used inside <WorkspaceProvider>");
  return ctx;
}

export function WorkspaceProvider({ children, readOnlyDemo = false }: { children: ReactNode; readOnlyDemo?: boolean }) {
  const auth = useAuth();
  const initialId = readOnlyDemo ? "demo" : getApiWorkspace().id || "demo";
  const [workspaces, setWorkspaces] = useState<WorkspaceSummary[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [activeId, setActiveId] = useState(initialId);
  const [detail, setDetail] = useState<WorkspaceDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(true);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [wizardSampleId, setWizardSampleId] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const activeRef = useRef(activeId);
  activeRef.current = activeId;
  const [detailNonce, setDetailNonce] = useState(0);

  /* Never overwrite the stored workspace while previewing the public demo anonymously. */
  const persist = useCallback(
    (id: string) => {
      if (!readOnlyDemo) persistActive(id);
    },
    [readOnlyDemo],
  );

  const applyDetail = useCallback((d: WorkspaceDetail) => {
    const ready = d.id === "demo" || (!!d.active_version && (d.state === "ready" || d.state === "ready_with_warnings"));
    setActiveCurrency(d.config?.currency, d.config?.currency_symbol);
    setDetail(d);
    setApiWorkspace(d.id, versionKeyOf(d), ready);
    setDetailLoading(false);
    setDetailError(null);
  }, []);

  const refreshList = useCallback(async (): Promise<WorkspaceSummary[]> => {
    try {
      const res = await apiGet<{ items: WorkspaceSummary[] }>("/api/workspaces", undefined, { workspace: null });
      setWorkspaces(res.items);
      setListError(null);
      setListLoading(false);
      return res.items;
    } catch (e: any) {
      setListError(e?.message ?? "Could not load workspaces.");
      setListLoading(false);
      return [];
    }
  }, []);

  const fallbackToDemo = useCallback(
    (message: string) => {
      activeRef.current = "demo";
      setActiveId("demo");
      persist("demo");
      setApiWorkspace("demo", "", false);
      setDetail(null);
      setDetailLoading(true);
      setDetailError(null);
      setNotice(message);
    },
    [persist],
  );

  const selectWorkspace = useCallback(
    (id: string) => {
      if (!id || id === activeRef.current) return;
      if (readOnlyDemo && id !== "demo") return;
      activeRef.current = id;
      setActiveId(id);
      persist(id);
      setApiWorkspace(id, "", false);
      setDetail(null);
      setDetailLoading(true);
      setDetailError(null);
      setSettingsOpen(false);
    },
    [persist, readOnlyDemo],
  );

  const refreshDetail = useCallback(async (): Promise<WorkspaceDetail | null> => {
    const id = activeRef.current;
    try {
      const d = await apiGet<WorkspaceDetail>(`/api/workspaces/${encodeURIComponent(id)}`, undefined, { workspace: null });
      if (activeRef.current !== id) return null;
      applyDetail(d);
      return d;
    } catch (e: any) {
      if (activeRef.current !== id) return null;
      if (e instanceof ApiError && e.status === 404) {
        fallbackToDemo("That workspace no longer exists — switched back to the demo workspace.");
        return null;
      }
      setDetailError(e?.message ?? "Could not load this workspace.");
      setDetailLoading(false);
      return null;
    }
  }, [applyDetail, fallbackToDemo]);

  /* Initial list + restore stored workspace */
  useEffect(() => {
    let cancelled = false;
    refreshList().then((items) => {
      if (cancelled) return;
      const id = activeRef.current;
      if (id !== "demo" && !items.some((w) => w.id === id)) {
        fallbackToDemo("The workspace you last opened is no longer available — switched back to the demo workspace.");
      }
    });
    return () => {
      cancelled = true;
    };
  }, [refreshList, fallbackToDemo]);

  /* Load metadata whenever the active workspace changes (or after an explicit refresh). */
  useEffect(() => {
    let cancelled = false;
    const ctrl = new AbortController();
    setDetailLoading(true);
    setDetailError(null);
    apiGet<WorkspaceDetail>(`/api/workspaces/${encodeURIComponent(activeId)}`, ctrl.signal, { workspace: null })
      .then((d) => {
        if (cancelled) return;
        applyDetail(d);
      })
      .catch((e: any) => {
        if (cancelled || e?.name === "AbortError") return;
        if (e instanceof ApiError && e.status === 404) {
          if (activeId === "demo") {
            setDetailError("The built-in demo workspace could not be loaded.");
            setDetailLoading(false);
          } else {
            fallbackToDemo("That workspace no longer exists — switched back to the demo workspace.");
          }
          return;
        }
        setDetailError(e?.message ?? "Could not load this workspace.");
        setDetailLoading(false);
      });
    return () => {
      cancelled = true;
      ctrl.abort();
    };
  }, [activeId, detailNonce, applyDetail, fallbackToDemo]);

  const activeDetail = detail && detail.id === activeId ? detail : null;

  /* While a job is queued/running, poll job status with backoff-ish cadence and refresh on terminal. */
  const jobActive = !!activeDetail && (activeDetail.state === "queued" || activeDetail.state === "running");
  const jobId = activeDetail?.active_job?.id ?? activeDetail?.active_job_id ?? null;
  useEffect(() => {
    if (!jobActive || !activeDetail) return;
    let cancelled = false;
    let timer: number | undefined;
    const ctrl = new AbortController();
    const id = activeDetail.id;

    const tick = async () => {
      if (cancelled) return;
      try {
        if (jobId) {
          const job = await apiGet<JobInfo>(
            `/api/workspaces/${encodeURIComponent(id)}/jobs/${encodeURIComponent(jobId)}`,
            ctrl.signal,
            { workspace: null },
          );
          if (cancelled) return;
          setDetail((prev) => (prev && prev.id === id ? { ...prev, active_job: job, latest_job: job } : prev));
          if (job.state === "succeeded" || job.state === "failed" || job.state === "cancelled") {
            const d = await apiGet<WorkspaceDetail>(`/api/workspaces/${encodeURIComponent(id)}`, ctrl.signal, { workspace: null });
            if (cancelled) return;
            if (activeRef.current === id) applyDetail(d);
            refreshList();
            return;
          }
        } else {
          const d = await apiGet<WorkspaceDetail>(`/api/workspaces/${encodeURIComponent(id)}`, ctrl.signal, { workspace: null });
          if (cancelled) return;
          if (activeRef.current === id) applyDetail(d);
          if (d.state !== "queued" && d.state !== "running") {
            refreshList();
            return;
          }
        }
      } catch (e: any) {
        if (e?.name === "AbortError" || cancelled) return;
        if (e instanceof ApiError && e.status === 404) {
          refreshList();
          return;
        }
      }
      if (!cancelled) timer = window.setTimeout(tick, 1500);
    };

    timer = window.setTimeout(tick, 700);
    return () => {
      cancelled = true;
      ctrl.abort();
      if (timer) window.clearTimeout(timer);
    };
  }, [jobActive, jobId, activeDetail?.id, applyDetail, refreshList]); // eslint-disable-line react-hooks/exhaustive-deps

  const adoptWorkspace = useCallback(
    (ws: WorkspaceDetail) => {
      activeRef.current = ws.id;
      setActiveId(ws.id);
      persist(ws.id);
      applyDetail(ws);
      refreshList();
    },
    [applyDetail, refreshList, persist],
  );

  const removeWorkspace = useCallback(
    async (id: string) => {
      const target = workspaces.find((w) => w.id === id);
      await apiDelete(`/api/workspaces/${encodeURIComponent(id)}`);
      const remaining = await refreshList();
      if (activeRef.current === id) {
        fallbackToDemo(`Deleted “${target?.name ?? "workspace"}”. Switched to the demo workspace.`);
      } else {
        setNotice(`Deleted “${target?.name ?? "workspace"}”.`);
      }
      if (remaining.length === 0) refreshList();
    },
    [workspaces, refreshList, fallbackToDemo],
  );

  const patchWorkspace = useCallback(
    async (id: string, patch: Record<string, any>): Promise<WorkspaceDetail> => {
      const d = await apiPatch<WorkspaceDetail>(`/api/workspaces/${encodeURIComponent(id)}`, patch);
      if (activeRef.current === id) applyDetail(d);
      refreshList();
      return d;
    },
    [applyDetail, refreshList],
  );

  const runWorkspace = useCallback(
    async (id: string, config?: Record<string, any>) => {
      const res = await apiPost<{ job_id: string; workspace: WorkspaceDetail; job: JobInfo }>(
        `/api/workspaces/${encodeURIComponent(id)}/run`,
        config ? { config } : {},
        undefined,
        { workspace: null },
      );
      if (activeRef.current === id && res.workspace) applyDetail(res.workspace);
      refreshList();
      return res;
    },
    [applyDetail, refreshList],
  );

  const createWorkspaceFromUpload = useCallback(
    async (payload: UploadCreatePayload) => {
      const res = await apiPost<{ workspace: WorkspaceDetail; job_id: string; job: JobInfo }>("/api/workspaces", payload, undefined, {
        workspace: null,
      });
      adoptWorkspace(res.workspace);
      return res;
    },
    [adoptWorkspace],
  );

  const createSampleWorkspace = useCallback(
    async (sampleId: string) => {
      const res = await apiPost<{ workspace: WorkspaceDetail; job_id: string; job: JobInfo }>(
        `/api/workspaces/samples/${encodeURIComponent(sampleId)}`,
        {},
        undefined,
        { workspace: null },
      );
      adoptWorkspace(res.workspace);
      return res;
    },
    [adoptWorkspace],
  );

  const moduleAvailable = useCallback(
    (key: ModuleKey): boolean => {
      if (!activeDetail) return false;
      if (activeDetail.modules_summary && key in activeDetail.modules_summary) {
        return !!activeDetail.modules_summary[key];
      }
      const entry = activeDetail.manifest?.[key] ?? activeDetail.module_availability?.[key];
      return !!entry?.available;
    },
    [activeDetail],
  );

  const moduleReason = useCallback(
    (key: ModuleKey): string => {
      const entry = activeDetail?.manifest?.[key] ?? activeDetail?.module_availability?.[key];
      return entry?.reason || MODULE_FALLBACK[key];
    },
    [activeDetail],
  );

  const moduleWarnings = useCallback(
    (key: ModuleKey): string[] => {
      const entry = activeDetail?.manifest?.[key] ?? activeDetail?.module_availability?.[key];
      return entry?.warnings ?? [];
    },
    [activeDetail],
  );

  /* ------------------------------------------------------------------
     Phase 2 permissions: derived from the signed-in identity and the
     caller's role on the active workspace. The backend re-checks every
     request, so these flags only shape the interface.
     ------------------------------------------------------------------ */
  const isLocal = auth.mode === "local" || auth.user?.is_local === true;
  const activeSummary = workspaces.find((w) => w.id === activeId) ?? null;
  const isDemoActive = activeId === "demo";
  const activeRole: string | null = isLocal ? "owner" : isDemoActive ? "viewer" : activeSummary?.role ?? "viewer";
  const canCreateWorkspace =
    isLocal ||
    auth.orgs.some((o) => roleAtLeast(o.role, "editor")) ||
    workspaces.some((w) => roleAtLeast(w.role, "editor"));
  const canEditActive = !isDemoActive && !activeDetail?.readonly && (isLocal || roleAtLeast(activeRole, "editor"));
  const canDeleteActive = !isDemoActive && (isLocal || roleAtLeast(activeRole, "owner"));

  const openWizard = useCallback(
    (opts?: { sampleId?: string | null }) => {
      if (!canCreateWorkspace) {
        setNotice(READ_ONLY_ADD_NOTICE);
        return;
      }
      setWizardSampleId(opts?.sampleId ?? null);
      setWizardOpen(true);
    },
    [canCreateWorkspace],
  );
  const closeWizard = useCallback(() => setWizardOpen(false), []);
  const openSettings = useCallback(() => {
    if (!canEditActive) {
      setNotice(
        isDemoActive
          ? "The built-in demo workspace is read-only. Add your own data to change settings."
          : `Your role (${roleLabel(activeRole)}) can view this workspace but not change its settings.`,
      );
      return;
    }
    setSettingsOpen(true);
  }, [canEditActive, isDemoActive, activeRole]);
  const closeSettings = useCallback(() => setSettingsOpen(false), []);

  const value = useMemo<WorkspaceContextValue>(
    () => ({
      workspaces,
      listLoading,
      listError,
      activeId,
      activeSummary,
      detail: activeDetail,
      detailLoading,
      detailError,
      notice,
      clearNotice: () => setNotice(null),
      setNotice,
      moduleAvailable,
      moduleReason,
      moduleWarnings,
      refreshList,
      refreshDetail,
      selectWorkspace,
      removeWorkspace,
      patchWorkspace,
      runWorkspace,
      createWorkspaceFromUpload,
      createSampleWorkspace,
      wizardOpen,
      wizardSampleId,
      openWizard,
      closeWizard,
      settingsOpen,
      openSettings,
      closeSettings,
      activeRole,
      canCreateWorkspace,
      canEditActive,
      canDeleteActive,
    }),
    [
      workspaces, listLoading, listError, activeId, activeSummary, activeDetail, detailLoading, detailError, notice,
      moduleAvailable, moduleReason, moduleWarnings, refreshList, refreshDetail, selectWorkspace,
      removeWorkspace, patchWorkspace, runWorkspace, createWorkspaceFromUpload, createSampleWorkspace,
      wizardOpen, wizardSampleId, openWizard, closeWizard, settingsOpen, openSettings, closeSettings,
      activeRole, canCreateWorkspace, canEditActive, canDeleteActive,
    ],
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

/* --------------------------------------------------------------------------
   Convenience selectors
   -------------------------------------------------------------------------- */
export function useModule(key: ModuleKey): { available: boolean; reason: string; warnings: string[] } {
  const ws = useWorkspace();
  return { available: ws.moduleAvailable(key), reason: ws.moduleReason(key), warnings: ws.moduleWarnings(key) };
}
