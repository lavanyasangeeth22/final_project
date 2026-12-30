import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Database,
  FileSpreadsheet,
  Info,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import Modal from "./Modal";
import JobProgress from "./JobProgress";
import { ApiError, apiGet, apiPost, apiUpload, useApi } from "../api";
import { useWorkspace } from "../workspace";
import { useAuth } from "../auth";
import { CURRENCY_OPTIONS, num } from "../format";
import type {
  CanonicalField,
  ColumnInfo,
  JobInfo,
  SampleInfo,
  UploadIntrospection,
  UploadPreview,
} from "../types";

type Step = "choose" | "map" | "review" | "run";

const FALLBACK_FIELDS: CanonicalField[] = [
  { key: "invoice", label: "Order / invoice ID", required: true, type: "string" },
  { key: "invoice_date", label: "Order date", required: true, type: "date" },
  { key: "description", label: "Product name / description", required: true, type: "string" },
  { key: "quantity", label: "Quantity", required: true, type: "number" },
  { key: "price", label: "Unit price", required: false, type: "number" },
  { key: "revenue", label: "Line revenue (if no unit price)", required: false, type: "number" },
  { key: "stock_code", label: "Product / SKU code", required: false, type: "string" },
  { key: "category", label: "Category", required: false, type: "string" },
  { key: "customer_id", label: "Customer ID", required: false, type: "string" },
  { key: "country", label: "Country", required: false, type: "string" },
  { key: "is_return", label: "Return / cancellation flag", required: false, type: "boolean" },
];

const DATE_FORMAT_LABELS: Record<string, string> = {
  auto: "Auto-detect (recommended)",
  YMD: "YYYY-MM-DD",
  DMY: "DD/MM/YYYY",
  MDY: "MM/DD/YYYY",
  DMY_DASH: "DD-MM-YYYY",
  MDY_DASH: "MM-DD-YYYY",
  YMD_SLASH: "YYYY/MM/DD",
  DMY_DOT: "DD.MM.YYYY",
  YMD_HMS: "YYYY-MM-DD HH:MM:SS",
  DMY_HMS: "DD/MM/YYYY HH:MM:SS",
  MDY_HMS: "MM/DD/YYYY HH:MM:SS",
};

const MODULE_LABELS: Record<string, string> = {
  overview: "Overview",
  forecast: "Demand Forecast",
  segments: "Customer Segments",
  churn_clv: "Churn & CLV",
  elasticity: "Pricing & Elasticity",
  targeting: "Campaign Targeting",
  insights: "Model Insights",
  assistant: "Pulse AI",
};

const ALLOWED_EXT = [".csv", ".xlsx", ".xls"];
const MAX_MB = 100;

function colName(c: ColumnInfo | string): string {
  return typeof c === "string" ? c : c.name;
}

function colType(c: ColumnInfo | string): string | undefined {
  if (typeof c === "string") return undefined;
  return c.inferred_type ?? c.inferred ?? c.type;
}

function humanSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${bytes} B`;
}

interface FormConfig {
  currency: string;
  default_margin_pct: number;
  forecast_horizon_weeks: number;
  outcome_months: number;
  remove_exact_duplicates: boolean;
  return_prefix: string;
  category_mode: string;
  default_horizon_weeks: number;
}

function initialConfig(): FormConfig {
  return {
    currency: "GBP",
    default_margin_pct: 35,
    forecast_horizon_weeks: 8,
    outcome_months: 12,
    remove_exact_duplicates: true,
    return_prefix: "",
    category_mode: "auto",
    default_horizon_weeks: 4,
  };
}

function validateMapping(
  mapping: Record<string, string | null>,
  fields: CanonicalField[],
): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const key of ["invoice", "invoice_date", "description", "quantity"]) {
    if (!mapping[key]) errors[key] = "Required — choose a column from your file.";
  }
  if (!mapping.price && !mapping.revenue) {
    errors.revenue = "Map either unit price or line revenue so revenue can be calculated.";
  }
  const seen = new Map<string, string>();
  for (const f of fields) {
    const col = mapping[f.key];
    if (!col) continue;
    const prev = seen.get(col);
    if (prev) {
      errors[f.key] = `“${col}” is already mapped to ${prev}. Each source column can only be used once.`;
    } else {
      seen.set(col, f.label);
    }
  }
  return errors;
}

export default function UploadWizard() {
  const ws = useWorkspace();
  const auth = useAuth();
  const navigate = useNavigate();
  const open = ws.wizardOpen;

  const samplesReq = useApi<{ items: SampleInfo[] }>("/api/samples", { workspace: null });
  const samples = samplesReq.data?.items ?? [];

  const [step, setStep] = useState<Step>("choose");
  const [fileError, setFileError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [info, setInfo] = useState<UploadIntrospection | null>(null);
  const [mapping, setMapping] = useState<Record<string, string | null>>({});
  const [name, setName] = useState("");
  const [dateFormat, setDateFormat] = useState("auto");
  const [sheet, setSheet] = useState<string | null>(null);
  const [sheetBusy, setSheetBusy] = useState(false);
  const [cfg, setCfg] = useState<FormConfig>(initialConfig);
  const [showAdvanced, setShowAdvanced] = useState(false);

  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [preview, setPreview] = useState<UploadPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);

  const [creating, setCreating] = useState(false);
  const [sampleBusy, setSampleBusy] = useState<string | null>(null);

  const [created, setCreated] = useState<{ workspaceId: string; jobId: string } | null>(null);
  const [job, setJob] = useState<JobInfo | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);

  const fields: CanonicalField[] = useMemo(
    () => (info?.canonical_fields && info.canonical_fields.length ? info.canonical_fields : FALLBACK_FIELDS),
    [info],
  );
  const columns = useMemo(() => (info?.columns ?? []).map(colName), [info]);

  const resetAll = useCallback(() => {
    setStep("choose");
    setFileError(null);
    setUploading(false);
    setDragging(false);
    setInfo(null);
    setMapping({});
    setName("");
    setDateFormat("auto");
    setSheet(null);
    setCfg(initialConfig());
    setShowAdvanced(false);
    setFieldErrors({});
    setFormError(null);
    setPreview(null);
    setPreviewing(false);
    setCreating(false);
    setSampleBusy(null);
    setCreated(null);
    setJob(null);
    setPollError(null);
    setRetrying(false);
  }, []);

  useEffect(() => {
    if (open) resetAll();
  }, [open, resetAll]);

  /* ---------------------------------------------------------------------
     Upload + introspection
     --------------------------------------------------------------------- */
  const applyIntrospection = (data: UploadIntrospection) => {
    setInfo(data);
    const next: Record<string, string | null> = {};
    for (const f of data.canonical_fields ?? FALLBACK_FIELDS) {
      next[f.key] = data.suggested_mapping?.[f.key] ?? null;
    }
    setMapping(next);
    setName(data.workspace_name || "");
    setSheet(data.selected_sheet ?? null);
    setDateFormat("auto");
    setFieldErrors({});
    setFormError(null);
    setPreview(null);
    setStep("map");
  };

  const handleFile = async (file: File | null | undefined) => {
    if (!file) return;
    setFileError(null);
    const lower = file.name.toLowerCase();
    if (!ALLOWED_EXT.some((ext) => lower.endsWith(ext))) {
      setFileError("Only .csv, .xlsx and .xls files are supported. Export your order data to one of those formats and try again.");
      return;
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      setFileError(`That file is larger than the ${MAX_MB} MB upload limit. Aggregate or split the export and try again.`);
      return;
    }
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", file, file.name);
      const data = await apiUpload<UploadIntrospection>("/api/workspaces/uploads", fd);
      setCfg(initialConfig());
      applyIntrospection(data);
    } catch (e: any) {
      setFileError(e?.message ?? "Could not read that file. Check it is a valid CSV or Excel export and try again.");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  };

  const changeSheet = async (nextSheet: string) => {
    if (!info || nextSheet === sheet) return;
    setSheetBusy(true);
    setFormError(null);
    try {
      const data = await apiGet<UploadIntrospection>(
        `/api/workspaces/uploads/${encodeURIComponent(info.upload_id)}?sheet_name=${encodeURIComponent(nextSheet)}`,
        undefined,
        { workspace: null },
      );
      setInfo(data);
      setSheet(data.selected_sheet ?? nextSheet);
      const next: Record<string, string | null> = {};
      for (const f of data.canonical_fields ?? FALLBACK_FIELDS) {
        next[f.key] = data.suggested_mapping?.[f.key] ?? null;
      }
      setMapping(next);
      setFieldErrors({});
      setFormError(null);
      setPreview(null);
    } catch (e: any) {
      setFormError(e?.message ?? "Could not read that sheet.");
    } finally {
      setSheetBusy(false);
    }
  };

  /* ---------------------------------------------------------------------
     Samples
     --------------------------------------------------------------------- */
  const startSample = async (sample: SampleInfo) => {
    if (sampleBusy) return;
    setSampleBusy(sample.id);
    setFileError(null);
    try {
      const res = await ws.createSampleWorkspace(sample.id);
      setCreated({ workspaceId: res.workspace.id, jobId: res.job_id });
      setJob(res.job ?? null);
      setPollError(null);
      setStep("run");
    } catch (e: any) {
      setFileError(e?.message ?? `Could not start the ${sample.name} sample.`);
    } finally {
      setSampleBusy(null);
    }
  };

  /* ---------------------------------------------------------------------
     Config payload + preview / create
     --------------------------------------------------------------------- */
  const buildConfig = (): Record<string, any> => ({
    currency: cfg.currency,
    default_margin_pct: Number(cfg.default_margin_pct),
    forecast_horizon_weeks: Number(cfg.forecast_horizon_weeks),
    outcome_months: Number(cfg.outcome_months),
    remove_exact_duplicates: !!cfg.remove_exact_duplicates,
    return_prefix: cfg.return_prefix.trim(),
    category_mode: cfg.category_mode,
    default_horizon_weeks: Number(cfg.default_horizon_weeks),
  });

  const cleanMapping = (): Record<string, string | null> => {
    const out: Record<string, string | null> = {};
    for (const f of fields) out[f.key] = mapping[f.key] || null;
    return out;
  };

  const runPreview = async () => {
    if (!info || previewing) return;
    const localErrors = validateMapping(mapping, fields);
    if (Object.keys(localErrors).length > 0) {
      setFieldErrors(localErrors);
      setFormError("Fix the highlighted mapping issues before previewing.");
      return;
    }
    setPreviewing(true);
    setFieldErrors({});
    setFormError(null);
    try {
      const data = await apiPost<UploadPreview>(
        `/api/workspaces/uploads/${encodeURIComponent(info.upload_id)}/preview`,
        { mapping: cleanMapping(), config: buildConfig(), date_format: dateFormat, sheet_name: sheet },
        undefined,
        { workspace: null },
      );
      setPreview(data);
      setStep("review");
    } catch (e: any) {
      if (e instanceof ApiError) {
        setFieldErrors(e.errors ?? {});
        setFormError(e.detail);
      } else {
        setFormError(e?.message ?? "Could not preview this data.");
      }
    } finally {
      setPreviewing(false);
    }
  };

  const createWorkspace = async () => {
    if (!info || creating) return;
    const localErrors = validateMapping(mapping, fields);
    if (Object.keys(localErrors).length > 0) {
      setStep("map");
      setFieldErrors(localErrors);
      setFormError("Fix the highlighted mapping issues before creating the workspace.");
      return;
    }
    setCreating(true);
    setFieldErrors({});
    setFormError(null);
    try {
      const res = await ws.createWorkspaceFromUpload({
        upload_id: info.upload_id,
        name: name.trim() || undefined,
        mapping: cleanMapping(),
        config: buildConfig(),
        date_format: dateFormat,
        sheet_name: sheet,
      });
      setCreated({ workspaceId: res.workspace.id, jobId: res.job_id });
      setJob(res.job ?? null);
      setPollError(null);
      setStep("run");
    } catch (e: any) {
      if (e instanceof ApiError) {
        const errs = e.errors ?? {};
        setFieldErrors(errs);
        setFormError(e.detail);
        if (Object.keys(errs).some((k) => k !== "rows" && k !== "workspace")) setStep("map");
      } else {
        setFormError(e?.message ?? "Could not create the workspace.");
      }
    } finally {
      setCreating(false);
    }
  };

  /* ---------------------------------------------------------------------
     Job polling for the wizard's run step
     --------------------------------------------------------------------- */
  const createdWs = created?.workspaceId;
  const createdJob = created?.jobId;
  useEffect(() => {
    if (!createdWs || !createdJob) return;
    let cancelled = false;
    let timer: number | undefined;
    const ctrl = new AbortController();
    const tick = async () => {
      if (cancelled) return;
      try {
        const j = await apiGet<JobInfo>(
          `/api/workspaces/${encodeURIComponent(createdWs)}/jobs/${encodeURIComponent(createdJob)}`,
          ctrl.signal,
          { workspace: null },
        );
        if (cancelled) return;
        setJob(j);
        setPollError(null);
        if (j.state === "succeeded" || j.state === "failed" || j.state === "cancelled") {
          if (ws.activeId === createdWs) ws.refreshDetail();
          ws.refreshList();
          return;
        }
      } catch (e: any) {
        if (e?.name === "AbortError" || cancelled) return;
        setPollError(e?.message ?? "Could not refresh progress. Retrying…");
      }
      if (!cancelled) timer = window.setTimeout(tick, 1200);
    };
    timer = window.setTimeout(tick, 350);
    return () => {
      cancelled = true;
      ctrl.abort();
      if (timer) window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [createdWs, createdJob]);

  const retryRun = async () => {
    if (!createdWs || retrying) return;
    setRetrying(true);
    setPollError(null);
    try {
      const res = await ws.runWorkspace(createdWs);
      setCreated({ workspaceId: createdWs, jobId: res.job_id });
      setJob((res as any).job ?? null);
    } catch (e: any) {
      setPollError(e?.message ?? "Could not start the analysis again.");
    } finally {
      setRetrying(false);
    }
  };

  /* ---------------------------------------------------------------------
     Step metadata
     --------------------------------------------------------------------- */
  const stepTitles: Record<Step, { eyebrow: string; title: string; subtitle: string }> = {
    choose: {
      eyebrow: "Add your data",
      title: "Bring your own sales data",
      subtitle: auth.authRequired
        ? "Upload a CSV or Excel export, or explore a synthetic sample dataset. New workspaces are private to your organisation."
        : "Upload a CSV or Excel export, or explore a synthetic sample dataset. Nothing leaves this machine.",
    },
    map: {
      eyebrow: "Step 2 of 4 · Map columns",
      title: "Match your columns to the analysis fields",
      subtitle: "We suggested a mapping from your column names — adjust anything that doesn't fit.",
    },
    review: {
      eyebrow: "Step 3 of 4 · Review",
      title: "Check the cleaned data before running",
      subtitle: "This is what the pipeline will use. Nothing is saved to a workspace until you run the analysis.",
    },
    run: {
      eyebrow: "Step 4 of 4 · Run analysis",
      title:
        job?.state === "succeeded"
          ? "Your workspace is ready"
          : job?.state === "failed" || job?.state === "cancelled"
            ? "The analysis stopped"
            : "Training your models",
      subtitle:
        job?.state === "succeeded"
          ? "Open the workspace to explore your dashboards, forecasts and exports."
          : job?.state === "failed" || job?.state === "cancelled"
            ? "Your settings and mapped data are kept — fix the issue and retry."
            : "You can close this dialog — the analysis keeps running in the background.",
    },
  };
  const meta = stepTitles[step];

  const closeWizard = () => {
    ws.closeWizard();
  };

  const activeDetail = ws.detail && created && ws.detail.id === created.workspaceId ? ws.detail : null;
  const succeeded = job?.state === "succeeded";
  const failed = job?.state === "failed" || job?.state === "cancelled";
  const successWarnings = succeeded && activeDetail ? activeDetail.warnings ?? [] : [];

  /* ---------------------------------------------------------------------
     Footer
     --------------------------------------------------------------------- */
  const footer = (() => {
    if (step === "choose") {
      return (
        <button type="button" className="btn btn-ghost" onClick={closeWizard}>
          Cancel
        </button>
      );
    }
    if (step === "map") {
      return (
        <>
          <button type="button" className="btn btn-ghost" onClick={closeWizard}>
            Cancel
          </button>
          <div className="modal-foot-spacer" />
          <button type="button" className="btn" onClick={() => setStep("choose")} disabled={previewing}>
            <ArrowLeft size={14} /> Choose a different file
          </button>
          <button type="button" className="btn btn-accent" onClick={runPreview} disabled={previewing}>
            {previewing ? <Loader2 size={14} className="spin" /> : <Sparkles size={14} />}
            {previewing ? "Validating…" : "Preview & validate"}
          </button>
        </>
      );
    }
    if (step === "review") {
      return (
        <>
          <button type="button" className="btn btn-ghost" onClick={closeWizard} disabled={creating}>
            Cancel
          </button>
          <div className="modal-foot-spacer" />
          <button type="button" className="btn" onClick={() => setStep("map")} disabled={creating}>
            <ArrowLeft size={14} /> Back to mapping
          </button>
          <button type="button" className="btn btn-accent" onClick={createWorkspace} disabled={creating}>
            {creating ? <Loader2 size={14} className="spin" /> : <Check size={14} />}
            {creating ? "Creating workspace…" : "Create workspace & run analysis"}
          </button>
        </>
      );
    }
    if (succeeded) {
      return (
        <>
          <div className="modal-foot-spacer" />
          <button
            type="button"
            className="btn btn-accent"
            data-autofocus
            onClick={() => {
              closeWizard();
              navigate("/");
            }}
          >
            Open workspace <ArrowRight size={14} />
          </button>
        </>
      );
    }
    if (failed) {
      return (
        <>
          <button type="button" className="btn btn-ghost" onClick={closeWizard}>
            Close
          </button>
          <div className="modal-foot-spacer" />
          {info && (
            <button
              type="button"
              className="btn"
              onClick={() => {
                setCreated(null);
                setJob(null);
                setPollError(null);
                setStep("map");
              }}
            >
              <ArrowLeft size={14} /> Back to mapping
            </button>
          )}
          <button type="button" className="btn btn-accent" onClick={retryRun} disabled={retrying}>
            <RefreshCw size={14} className={retrying ? "spin" : ""} /> {retrying ? "Queuing retry…" : "Retry analysis"}
          </button>
        </>
      );
    }
    return (
      <>
        <span className="modal-foot-note">
          <Loader2 size={13} className="spin" /> Analysis runs in the background — safe to close this dialog.
        </span>
        <div className="modal-foot-spacer" />
        <button type="button" className="btn" onClick={closeWizard}>
          Close
        </button>
      </>
    );
  })();

  /* ---------------------------------------------------------------------
     Render
     --------------------------------------------------------------------- */
  const renderChoose = () => (
    <div className="wizard-choose">
      <div
        className={`dropzone ${dragging ? "dragging" : ""} ${uploading ? "busy" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          if (!uploading) setDragging(true);
        }}
        onDragLeave={(e) => {
          e.preventDefault();
          setDragging(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (!uploading) handleFile(e.dataTransfer.files?.[0]);
        }}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,.xlsx,.xls"
          className="sr-only"
          aria-label="Choose a CSV or Excel file to upload"
          onChange={(e) => handleFile(e.target.files?.[0])}
          disabled={uploading}
        />
        <span className="dropzone-icon" aria-hidden="true">
          {uploading ? <Loader2 size={26} className="spin" /> : <FileSpreadsheet size={26} />}
        </span>
        <div className="dropzone-text">
          <strong>{uploading ? "Reading your file…" : "Drop your CSV or Excel file here"}</strong>
          <span>
            or{" "}
            <button
              type="button"
              className="link-btn"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
            >
              browse for a file
            </button>{" "}
            from this computer
          </span>
          <small>.csv, .xlsx or .xls · up to {MAX_MB} MB · up to 2,000,000 rows and 80 columns</small>
        </div>
      </div>

      {fileError && (
        <div className="inline-alert error" role="alert">
          <AlertTriangle size={15} />
          <span>{fileError}</span>
        </div>
      )}

      <div className="wizard-what">
        <div className="wizard-what-head">
          <Info size={14} />
          <span>
            <strong>What you need:</strong> one row per order line with an order ID, date, product, quantity and either a unit
            price or line total. Optional columns (customer ID, category, country) unlock more modules.
          </span>
        </div>
      </div>

      <div className="wizard-samples-head">
        <div>
          <h3>Or start from a synthetic sample</h3>
          <p>Curated datasets that show what the platform can do — useful for trying features or comparing scenarios.</p>
        </div>
      </div>

      {samplesReq.loading && !samplesReq.data && (
        <div className="state-block">
          <Loader2 size={20} className="spin" /> Loading samples…
        </div>
      )}
      {samplesReq.error && (
        <div className="inline-alert error" role="alert">
          <AlertTriangle size={15} />
          <span>{samplesReq.error instanceof Error ? samplesReq.error.message : String(samplesReq.error)}</span>
          <button type="button" className="btn btn-sm" onClick={samplesReq.reload}>
            Retry
          </button>
        </div>
      )}
      <div className="sample-grid">
        {samples.map((s) => (
          <article className="sample-card" key={s.id}>
            <div className="sample-card-top">
              <span className="sample-card-icon" aria-hidden="true">
                <Database size={17} />
              </span>
              <div>
                <h4>{s.name}</h4>
                <span className="sample-vertical">
                  {s.vertical} · {s.currency}
                </span>
              </div>
            </div>
            <p className="sample-desc">{s.description}</p>
            <dl className="sample-stats">
              <div>
                <dt>Rows</dt>
                <dd>{num(s.rows)}</dd>
              </div>
              <div>
                <dt>Weeks</dt>
                <dd>{num(s.weeks)}</dd>
              </div>
              <div>
                <dt>Customers</dt>
                <dd>{s.includes_customer_id ? num(s.customers) : "None"}</dd>
              </div>
              <div>
                <dt>Categories</dt>
                <dd>{s.categories.length}</dd>
              </div>
            </dl>
            <ul className="sample-highlights">
              {s.highlights.map((h) => (
                <li key={h}>
                  <Check size={12} /> {h}
                </li>
              ))}
            </ul>
            <button
              type="button"
              className="btn btn-sm btn-accent sample-use"
              onClick={() => startSample(s)}
              disabled={!!sampleBusy}
            >
              {sampleBusy === s.id ? <Loader2 size={14} className="spin" /> : <Sparkles size={14} />}
              {sampleBusy === s.id ? "Starting…" : "Use this sample"}
            </button>
          </article>
        ))}
      </div>
    </div>
  );

  const renderMap = () => {
    if (!info) return null;
    const allErrors = Object.values(fieldErrors).filter(Boolean);
    const multiSheet = (info.sheet_names?.length ?? 0) > 1;
    const sampleRows = info.sample_rows ?? [];
    const sampleCols = columns.slice(0, 8);
    return (
      <div className="wizard-map">
        <div className="file-bar">
          <span className="file-bar-icon" aria-hidden="true">
            <FileSpreadsheet size={18} />
          </span>
          <div className="file-bar-text">
            <strong>{info.filename}</strong>
            <span>
              {num(info.row_count)} rows · {humanSize(info.size_bytes)}
              {info.selected_sheet ? ` · sheet “${info.selected_sheet}”` : ""}
            </span>
          </div>
          {multiSheet && (
            <label className="field field-inline">
              <span>Sheet</span>
              <select
                value={sheet ?? ""}
                onChange={(e) => changeSheet(e.target.value)}
                disabled={sheetBusy}
                aria-label="Worksheet"
              >
                {(info.sheet_names ?? []).map((sn) => (
                  <option key={sn} value={sn}>
                    {sn}
                  </option>
                ))}
              </select>
              {sheetBusy && <Loader2 size={14} className="spin" />}
            </label>
          )}
          <button type="button" className="btn btn-sm" onClick={() => setStep("choose")} disabled={previewing}>
            Change file
          </button>
        </div>

        {(formError || allErrors.length > 0) && (
          <div className="inline-alert error" role="alert">
            <AlertTriangle size={15} />
            <div>
              {formError && <strong>{formError}</strong>}
              {allErrors.length > 0 && (
                <ul>
                  {Array.from(new Set(allErrors)).map((msg) => (
                    <li key={msg}>{msg}</li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}

        <div className="wizard-map-grid">
          <div className="mapping-panel">
            <div className="panel-head">
              <h3>Column mapping</h3>
              <span className="panel-hint">
                {Object.values(mapping).filter(Boolean).length} of {columns.length} columns used
              </span>
            </div>
            <div className="mapping-list">
              {fields.map((f) => {
                const required = ["invoice", "invoice_date", "description", "quantity"].includes(f.key);
                const err = fieldErrors[f.key];
                const value = mapping[f.key] ?? "";
                return (
                  <div className={`mapping-row ${err ? "has-error" : ""} ${value ? "mapped" : ""}`} key={f.key}>
                    <div className="mapping-label">
                      <label htmlFor={`map-${f.key}`}>
                        {f.label}
                        {required ? (
                          <span className="req">Required</span>
                        ) : f.key === "price" || f.key === "revenue" ? (
                          <span className="req soft">Required (one of)</span>
                        ) : (
                          <span className="opt">Optional</span>
                        )}
                      </label>
                      {f.hint && <small>{f.hint}</small>}
                    </div>
                    <div className="mapping-select">
                      <select
                        id={`map-${f.key}`}
                        value={value}
                        aria-invalid={!!err}
                        aria-describedby={err ? `map-${f.key}-err` : undefined}
                        onChange={(e) => {
                          const v = e.target.value || null;
                          setMapping((m) => ({ ...m, [f.key]: v }));
                          setFieldErrors((fe) => {
                            if (!fe[f.key]) return fe;
                            const next = { ...fe };
                            delete next[f.key];
                            return next;
                          });
                        }}
                      >
                        <option value="">— Not mapped —</option>
                        {columns.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>
                      {value && <Check size={14} className="mapping-ok" aria-hidden="true" />}
                    </div>
                    {err && (
                      <div className="mapping-err" id={`map-${f.key}-err`}>
                        {err}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
            <div className="mapping-tip">
              <ShieldAlert size={14} />
              <span>
                Don't map names, emails, addresses or other personal data — only customer IDs are needed for customer
                analytics. Unmapped columns are discarded after cleaning.
              </span>
            </div>
          </div>

          <div className="mapping-side">
            <div className="panel-head">
              <h3>Sample from your file</h3>
              <span className="panel-hint">First {sampleRows.length} rows</span>
            </div>
            <div className="table-wrap sample-table-wrap">
              <table className="table table-compact sample-table">
                <thead>
                  <tr>
                    {sampleCols.map((c) => {
                      const raw = info.columns.find((x) => colName(x) === c);
                      const t = raw ? colType(raw) : undefined;
                      return (
                        <th key={c}>
                          {c}
                          {t && <small className="col-type">{t}</small>}
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody>
                  {sampleRows.length === 0 ? (
                    <tr>
                      <td colSpan={Math.max(1, sampleCols.length)} className="muted">
                        No preview rows available.
                      </td>
                    </tr>
                  ) : (
                    sampleRows.map((row, i) => (
                      <tr key={i}>
                        {sampleCols.map((c) => (
                          <td key={c}>{row[c] === null || row[c] === undefined || row[c] === "" ? <span className="muted">—</span> : String(row[c])}</td>
                        ))}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
            {columns.length > sampleCols.length && (
              <p className="fine-print">
                + {columns.length - sampleCols.length} more columns ({columns.slice(8).join(", ")})
              </p>
            )}

            <div className="map-settings">
              <div className="panel-head">
                <h3>Workspace settings</h3>
              </div>
              <div className="form-grid">
                <div className="field">
                  <label htmlFor="wiz-name">Workspace name</label>
                  <input
                    id="wiz-name"
                    type="text"
                    value={name}
                    maxLength={60}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="My workspace"
                  />
                </div>
                <div className="field">
                  <label htmlFor="wiz-date">Date format</label>
                  <select id="wiz-date" value={dateFormat} onChange={(e) => setDateFormat(e.target.value)}>
                    {(info.date_formats ?? Object.keys(DATE_FORMAT_LABELS)).map((df) => (
                      <option key={df} value={df}>
                        {DATE_FORMAT_LABELS[df] ?? df}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="wiz-currency">Currency</label>
                  <select id="wiz-currency" value={cfg.currency} onChange={(e) => setCfg((c) => ({ ...c, currency: e.target.value }))}>
                    {(info.currencies?.length ? info.currencies : CURRENCY_OPTIONS).map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.code} ({c.symbol.trim()}) — {c.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <button
                type="button"
                className="link-btn advanced-toggle"
                aria-expanded={showAdvanced}
                onClick={() => setShowAdvanced((s) => !s)}
              >
                {showAdvanced ? "Hide" : "Show"} advanced analysis settings
              </button>
              {showAdvanced && (
                <div className="form-grid form-grid-2">
                  <div className="field">
                    <label htmlFor="wiz-margin">Default gross margin (%)</label>
                    <input
                      id="wiz-margin"
                      type="number"
                      min={1}
                      max={95}
                      step={1}
                      value={cfg.default_margin_pct}
                      onChange={(e) => setCfg((c) => ({ ...c, default_margin_pct: Number(e.target.value) }))}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="wiz-horizon">Forecast horizon (weeks, 4–12)</label>
                    <input
                      id="wiz-horizon"
                      type="number"
                      min={4}
                      max={12}
                      step={1}
                      value={cfg.forecast_horizon_weeks}
                      onChange={(e) => setCfg((c) => ({ ...c, forecast_horizon_weeks: Number(e.target.value) }))}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="wiz-outcome">Churn outcome window</label>
                    <select
                      id="wiz-outcome"
                      value={cfg.outcome_months}
                      onChange={(e) => setCfg((c) => ({ ...c, outcome_months: Number(e.target.value) }))}
                    >
                      <option value={12}>12 months (needs 24+ months history)</option>
                      <option value={6}>6 months</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="wiz-catmode">Category derivation</label>
                    <select
                      id="wiz-catmode"
                      value={cfg.category_mode}
                      onChange={(e) => setCfg((c) => ({ ...c, category_mode: e.target.value }))}
                    >
                      <option value="auto">Auto — use mapped column, else classify from product names</option>
                      <option value="mapped">Mapped column only</option>
                      <option value="classifier">Classify from product names</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="wiz-prefix">Return / cancellation prefix (optional)</label>
                    <input
                      id="wiz-prefix"
                      type="text"
                      maxLength={3}
                      value={cfg.return_prefix}
                      placeholder="e.g. C"
                      onChange={(e) => setCfg((c) => ({ ...c, return_prefix: e.target.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase() }))}
                    />
                  </div>
                  <div className="field field-check">
                    <label>
                      <input
                        type="checkbox"
                        checked={cfg.remove_exact_duplicates}
                        onChange={(e) => setCfg((c) => ({ ...c, remove_exact_duplicates: e.target.checked }))}
                      />{" "}
                      Remove exact duplicate order lines
                    </label>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  };

  const renderReview = () => {
    if (!preview) return null;
    const counts = preview.counts ?? {};
    const quality = preview.quality;
    const modules = Object.entries(preview.module_availability ?? {}).filter(([k]) => k !== "assistant");
    const rows = preview.preview_rows ?? [];
    const rowCols: { key: string; label: string }[] = [
      { key: "invoice", label: "Order" },
      { key: "date", label: "Date" },
      { key: "description", label: "Product" },
      { key: "quantity", label: "Qty" },
      { key: "price", label: "Price" },
      { key: "revenue", label: "Revenue" },
      { key: "customer_id", label: "Customer" },
      { key: "category", label: "Category" },
    ];
    const cats = preview.categories ?? [];
    const windowBasis = preview.windows?.window_basis;
    return (
      <div className="wizard-review">
        {formError && (
          <div className="inline-alert error" role="alert">
            <AlertTriangle size={15} />
            <div>
              <strong>{formError}</strong>
              {Object.keys(fieldErrors).length > 0 && (
                <ul>
                  {Array.from(new Set(Object.values(fieldErrors))).map((m) => (
                    <li key={m}>{m}</li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}

        <div className="review-stats">
          <div className="review-stat">
            <span>Clean order lines</span>
            <strong>{num(counts.rows_clean ?? 0)}</strong>
            <small>from {num(counts.rows_raw ?? quality?.rows_raw ?? 0)} raw rows</small>
          </div>
          <div className="review-stat">
            <span>Date range</span>
            <strong className="small">{preview.date_start ?? "—"} → {preview.date_end ?? "—"}</strong>
            <small>{counts.weeks_count ? `${num(counts.weeks_count)} weeks · ${num(counts.weeks_with_revenue ?? 0)} with revenue` : "weekly grid built on run"}</small>
          </div>
          <div className="review-stat">
            <span>Customers</span>
            <strong>{counts.has_customer_column === false ? "None" : num(counts.customers ?? 0)}</strong>
            <small>{counts.has_customer_column === false ? "No customer ID mapped" : "With a customer ID"}</small>
          </div>
          <div className="review-stat">
            <span>Currency</span>
            <strong>
              {preview.currency_symbol} {preview.currency}
            </strong>
            <small>{cats.length} categories · {preview.category_mode ?? "auto"} mode</small>
          </div>
        </div>

        {(windowBasis === "auto_6m_short_history" || (preview.windows?.eff_outcome_months && preview.windows.eff_outcome_months !== (preview.config?.outcome_months ?? 12))) && (
          <div className="inline-alert warn" role="status">
            <Info size={15} />
            <span>
              <strong>Outcome window adjusted:</strong> your history is under 24 months, so churn and CLV will use a{" "}
              {preview.windows?.eff_outcome_months ?? 6}-month outcome window instead of 12 months. Everything else is unaffected.
            </span>
          </div>
        )}

        <div className="review-grid">
          <section className="review-panel">
            <h3>Data quality</h3>
            {quality ? (
              <ul className="funnel-list compact">
                <li className="funnel-row neutral">
                  <span>Raw rows</span>
                  <strong>{num(quality.rows_raw)}</strong>
                </li>
                {quality.duplicates_removed > 0 && (
                  <li className="funnel-row minus">
                    <span>Exact duplicates removed</span>
                    <strong>−{num(quality.duplicates_removed)}</strong>
                  </li>
                )}
                {quality.invalid_date_removed > 0 && (
                  <li className="funnel-row minus">
                    <span>Invalid / missing dates removed</span>
                    <strong>−{num(quality.invalid_date_removed)}</strong>
                  </li>
                )}
                {quality.cancelled_removed > 0 && (
                  <li className="funnel-row minus">
                    <span>Returns / cancellations removed</span>
                    <strong>−{num(quality.cancelled_removed)}</strong>
                  </li>
                )}
                {quality.non_product_removed > 0 && (
                  <li className="funnel-row minus">
                    <span>Non-product / non-positive rows removed</span>
                    <strong>−{num(quality.non_product_removed)}</strong>
                  </li>
                )}
                {quality.nonpositive_qty_removed > 0 && (
                  <li className="funnel-row minus">
                    <span>Non-positive quantity removed</span>
                    <strong>−{num(quality.nonpositive_qty_removed)}</strong>
                  </li>
                )}
                {quality.nonpositive_price_removed > 0 && (
                  <li className="funnel-row minus">
                    <span>Non-positive price removed</span>
                    <strong>−{num(quality.nonpositive_price_removed)}</strong>
                  </li>
                )}
                <li className="funnel-row plus">
                  <span>Clean transaction lines</span>
                  <strong>{num(quality.rows_clean)}</strong>
                </li>
              </ul>
            ) : (
              <p className="muted">Quality summary unavailable.</p>
            )}
            {quality && quality.missing_customer_rows_clean > 0 && (
              <p className="fine-print">
                {num(quality.missing_customer_rows_clean)} clean lines have no customer ID ({quality.missing_customer_revenue_share_pct?.toFixed?.(1) ?? "0"}% of
                revenue). They stay in revenue analysis but are excluded from customer models.
              </p>
            )}
            {cats.length > 0 && (
              <>
                <h3 className="review-subhead">Categories ({cats.length})</h3>
                <div className="tag-cloud">
                  {cats.slice(0, 12).map((c) => (
                    <span className="tag" key={c}>
                      {c}
                    </span>
                  ))}
                  {cats.length > 12 && <span className="tag">+{cats.length - 12} more</span>}
                </div>
              </>
            )}
          </section>

          <section className="review-panel">
            <h3>Modules expected to be available</h3>
            <ul className="module-check-list">
              {modules.map(([key, entry]) => (
                <li key={key} className={entry.available ? "ok" : "off"}>
                  <span className="module-check-icon" aria-hidden="true">
                    {entry.available ? <CheckCircle2 size={16} /> : <ShieldAlert size={16} />}
                  </span>
                  <div>
                    <strong>{MODULE_LABELS[key] ?? key}</strong>
                    {entry.available ? (
                      <span>
                        Available
                        {entry.warnings && entry.warnings.length > 0 ? ` · ${entry.warnings[0]}` : ""}
                      </span>
                    ) : (
                      <span>{entry.reason ?? "Not enough data for this module."}</span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
            <p className="fine-print">
              Final availability is confirmed once the analysis finishes — some models (such as pricing elasticity) can only be
              checked on the trained data.
            </p>
            <h3 className="review-subhead">Analysis settings</h3>
            <dl className="review-facts">
              <div>
                <dt>Workspace name</dt>
                <dd>{name.trim() || info?.workspace_name || "My workspace"}</dd>
              </div>
              <div>
                <dt>Forecast horizon</dt>
                <dd>{preview.config?.forecast_horizon_weeks ?? cfg.forecast_horizon_weeks} weeks</dd>
              </div>
              <div>
                <dt>Churn outcome window</dt>
                <dd>{preview.windows?.eff_outcome_months ?? preview.config?.outcome_months ?? cfg.outcome_months} months</dd>
              </div>
              <div>
                <dt>Default gross margin</dt>
                <dd>{preview.config?.default_margin_pct ?? cfg.default_margin_pct}%</dd>
              </div>
              <div>
                <dt>Exact duplicates</dt>
                <dd>{(preview.config?.remove_exact_duplicates ?? cfg.remove_exact_duplicates) ? "Removed" : "Kept"}</dd>
              </div>
            </dl>
          </section>
        </div>

        <section className="review-panel">
          <div className="panel-head">
            <h3>Cleaned rows preview</h3>
            <span className="panel-hint">First {rows.length} normalized order lines</span>
          </div>
          <div className="table-wrap">
            <table className="table table-compact">
              <thead>
                <tr>
                  {rowCols.map((c) => (
                    <th key={c.key} className={["quantity", "price", "revenue"].includes(c.key) ? "num" : ""}>
                      {c.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i}>
                    {rowCols.map((c) => {
                      const v = r[c.key];
                      if (c.key === "price" || c.key === "revenue") {
                        return (
                          <td key={c.key} className="num">
                            {v == null ? "—" : `${preview.currency_symbol}${Number(v).toFixed(2)}`}
                          </td>
                        );
                      }
                      if (c.key === "quantity") {
                        return (
                          <td key={c.key} className="num">
                            {v == null ? "—" : num(Number(v))}
                          </td>
                        );
                      }
                      return <td key={c.key}>{v == null || v === "" ? <span className="muted">—</span> : String(v)}</td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="fine-print">
            Creating the workspace stores only these normalized order lines and deletes the uploaded original file. Running the
            analysis takes about 30–90 seconds and can be resumed if you reload.
          </p>
        </section>
      </div>
    );
  };

  const renderRun = () => {
    const detailWarnings = successWarnings;
    const modulesReady = activeDetail
      ? Object.entries(activeDetail.modules_summary ?? {}).filter(([k, v]) => v && k !== "assistant").length
      : null;
    const modulesTotal = activeDetail
      ? Object.keys(activeDetail.modules_summary ?? {}).filter((k) => k !== "assistant").length
      : null;
    return (
      <div className="wizard-run">
        <JobProgress
          job={job}
          workspaceId={createdWs}
          state={job?.state}
          workspaceName={activeDetail?.name || (created ? "New workspace" : undefined)}
          error={job?.state === "failed" ? job?.error : null}
          canManage
          onChanged={(res) => {
            if (res?.job?.id) {
              setCreated((prev) => (prev ? { ...prev, jobId: res.job!.id } : prev));
              setJob(res.job);
              setPollError(null);
            }
            if (createdWs && ws.activeId === createdWs) ws.refreshDetail();
            ws.refreshList();
          }}
          onRetry={retryRun}
          compact
        />
        {pollError && (job?.state === "queued" || job?.state === "running") && (
          <div className="inline-alert warn" role="status">
            <Loader2 size={14} className="spin" />
            <span>{pollError}</span>
          </div>
        )}
        {succeeded && (
          <div className="run-ready">
            <div className="run-ready-head">
              <CheckCircle2 size={18} />
              <strong>
                {modulesReady != null && modulesTotal != null
                  ? `${modulesReady} of ${modulesTotal} modules are available for this dataset.`
                  : "Your workspace is ready."}
              </strong>
            </div>
            {detailWarnings.length > 0 && (
              <div className="inline-alert warn" role="status">
                <Info size={15} />
                <div>
                  <strong>Some modules have warnings or are unavailable:</strong>
                  <ul>
                    {detailWarnings.map((w) => (
                      <li key={w}>{w}</li>
                    ))}
                  </ul>
                </div>
              </div>
            )}
            <p className="fine-print">
              You can rerun the analysis or change settings at any time. Previous ready versions stay available until the new
              run succeeds.
            </p>
          </div>
        )}
        {failed && (
          <p className="fine-print">
            Nothing was lost: your normalized order lines and settings are saved. Retry the analysis, or go back to adjust the
            mapping.
          </p>
        )}
      </div>
    );
  };

  return (
    <Modal
      open={open}
      onClose={closeWizard}
      eyebrow={meta.eyebrow}
      title={meta.title}
      subtitle={meta.subtitle}
      size={step === "choose" || step === "map" || step === "review" ? "xl" : "md"}
      footer={footer}
      closeOnBackdrop={step !== "map" && step !== "review"}
      labelledBy="wizard-title"
    >
      {step === "choose" && renderChoose()}
      {step === "map" && renderMap()}
      {step === "review" && renderReview()}
      {step === "run" && renderRun()}
    </Modal>
  );
}
