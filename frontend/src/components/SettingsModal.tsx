import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, Loader2, Lock, Play, RefreshCw, Save, Trash2 } from "lucide-react";
import Modal from "./Modal";
import { ApiError } from "../api";
import { useAuth } from "../auth";
import { useWorkspace } from "../workspace";
import { CURRENCY_OPTIONS } from "../format";

const TRAINING_KEYS = [
  "currency",
  "forecast_horizon_weeks",
  "outcome_months",
  "remove_exact_duplicates",
  "return_prefix",
  "category_mode",
];

interface SettingsForm {
  name: string;
  currency: string;
  default_margin_pct: number;
  forecast_horizon_weeks: number;
  outcome_months: number;
  default_horizon_weeks: number;
  remove_exact_duplicates: boolean;
  return_prefix: string;
  category_mode: string;
}

function formFromDetail(d: any): SettingsForm {
  const cfg = d?.config ?? {};
  return {
    name: d?.name ?? "",
    currency: cfg.currency ?? "GBP",
    default_margin_pct: cfg.default_margin_pct ?? 35,
    forecast_horizon_weeks: cfg.forecast_horizon_weeks ?? 8,
    outcome_months: cfg.outcome_months ?? 12,
    default_horizon_weeks: cfg.default_horizon_weeks ?? 4,
    remove_exact_duplicates: cfg.remove_exact_duplicates !== false,
    return_prefix: cfg.return_prefix ?? "",
    category_mode: cfg.category_mode ?? "auto",
  };
}

export default function SettingsModal() {
  const ws = useWorkspace();
  const auth = useAuth();
  const open = ws.settingsOpen;
  const deleteScope = auth.authRequired ? "from your organisation" : "from this machine";
  const detail = ws.detail;
  const isDemo = detail?.readonly || detail?.kind === "demo";

  const [form, setForm] = useState<SettingsForm>(() => formFromDetail(detail));
  const [saving, setSaving] = useState<"save" | "rerun" | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  const [deleteInput, setDeleteInput] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setForm(formFromDetail(detail));
    setFieldErrors({});
    setFormError(null);
    setSavedMsg(null);
    setDeleteInput("");
    setDeleteError(null);
    setDeleting(false);
    setSaving(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, detail?.id]);

  const trainingChanged = useMemo(() => {
    if (!detail?.config) return false;
    const cfg = detail.config;
    if (form.currency !== cfg.currency) return true;
    if (Number(form.forecast_horizon_weeks) !== Number(cfg.forecast_horizon_weeks)) return true;
    if (Number(form.outcome_months) !== Number(cfg.outcome_months)) return true;
    if (!!form.remove_exact_duplicates !== !!cfg.remove_exact_duplicates) return true;
    if ((form.return_prefix || "").toUpperCase() !== (cfg.return_prefix || "").toUpperCase()) return true;
    if ((form.category_mode || "auto") !== (cfg.category_mode || "auto")) return true;
    return false;
  }, [form, detail]);

  const nameChanged = !!detail && form.name.trim() !== detail.name && form.name.trim() !== "";
  const hasChanges =
    trainingChanged ||
    nameChanged ||
    (detail?.config &&
      (Number(form.default_margin_pct) !== Number(detail.config.default_margin_pct) ||
        Number(form.default_horizon_weeks) !== Number(detail.config.default_horizon_weeks)));
  const busy = saving !== null || detail?.state === "queued" || detail?.state === "running";
  const jobRunning = detail?.state === "queued" || detail?.state === "running";

  const patch = (p: Partial<SettingsForm>) => {
    setForm((f) => ({ ...f, ...p }));
    setSavedMsg(null);
  };

  const save = async (andRerun: boolean) => {
    if (!detail || saving) return;
    if (!form.name.trim()) {
      setFieldErrors({ name: "Workspace name cannot be blank." });
      setFormError("Workspace name cannot be blank.");
      return;
    }
    setSaving(andRerun ? "rerun" : "save");
    setFieldErrors({});
    setFormError(null);
    setSavedMsg(null);
    try {
      await ws.patchWorkspace(detail.id, {
        name: form.name.trim(),
        config: {
          currency: form.currency,
          default_margin_pct: Number(form.default_margin_pct),
          forecast_horizon_weeks: Number(form.forecast_horizon_weeks),
          outcome_months: Number(form.outcome_months),
          default_horizon_weeks: Number(form.default_horizon_weeks),
          remove_exact_duplicates: !!form.remove_exact_duplicates,
          return_prefix: (form.return_prefix || "").trim().toUpperCase(),
          category_mode: form.category_mode,
        },
      });
      if (andRerun) {
        await ws.runWorkspace(detail.id);
        ws.setNotice("Settings saved and analysis queued — progress will appear on the page.");
        ws.closeSettings();
      } else {
        if (trainingChanged) {
          ws.setNotice("Settings saved. Rerun the analysis when you are ready to refresh results with the new settings.");
        } else {
          ws.setNotice("Settings saved.");
        }
        ws.closeSettings();
      }
    } catch (e: any) {
      if (e instanceof ApiError) {
        setFieldErrors(e.errors ?? {});
        setFormError(e.detail);
      } else {
        setFormError(e?.message ?? "Could not save settings.");
      }
    } finally {
      setSaving(null);
    }
  };

  const rerunOnly = async () => {
    if (!detail || saving) return;
    setSaving("rerun");
    setFieldErrors({});
    setFormError(null);
    try {
      await ws.runWorkspace(detail.id);
      ws.setNotice("Analysis queued — progress will appear on the page.");
      setSavedMsg("Analysis queued.");
      ws.closeSettings();
    } catch (e: any) {
      if (e instanceof ApiError) {
        setFieldErrors(e.errors ?? {});
        setFormError(e.detail);
      } else {
        setFormError(e?.message ?? "Could not start the analysis.");
      }
    } finally {
      setSaving(null);
    }
  };

  const doDelete = async () => {
    if (!detail || deleting) return;
    if (deleteInput.trim() !== detail.name) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await ws.removeWorkspace(detail.id);
      ws.closeSettings();
    } catch (e: any) {
      setDeleteError(e?.message ?? "Could not delete this workspace.");
    } finally {
      setDeleting(false);
    }
  };

  const fieldError = (key: string) => fieldErrors[key];

  const footer = isDemo ? (
    <button type="button" className="btn" onClick={ws.closeSettings}>
      Close
    </button>
  ) : (
    <>
      <button type="button" className="btn btn-ghost" onClick={ws.closeSettings} disabled={saving !== null}>
        Cancel
      </button>
      <div className="modal-foot-spacer" />
      {trainingChanged ? (
        <>
          <button type="button" className="btn" onClick={() => save(false)} disabled={!hasChanges || busy || saving !== null}>
            {saving === "save" ? <Loader2 size={14} className="spin" /> : <Save size={14} />} Save without rerunning
          </button>
          <button type="button" className="btn btn-accent" onClick={() => save(true)} disabled={!hasChanges || busy || saving !== null}>
            {saving === "rerun" ? <Loader2 size={14} className="spin" /> : <Play size={14} />} Save &amp; rerun analysis
          </button>
        </>
      ) : (
        <button type="button" className="btn btn-accent" onClick={() => save(false)} disabled={!hasChanges || busy || saving !== null}>
          {saving ? <Loader2 size={14} className="spin" /> : <Save size={14} />} Save changes
        </button>
      )}
    </>
  );

  return (
    <Modal
      open={open}
      onClose={() => {
        if (saving === null) ws.closeSettings();
      }}
      eyebrow="Workspace settings"
      title={detail ? detail.name : "Workspace settings"}
      subtitle={isDemo ? "The built-in demo workspace is read-only." : "Change display, analysis and cleaning settings for this workspace."}
      size="lg"
      footer={footer}
      labelledBy="settings-title"
    >
      {isDemo ? (
        <div className="settings-readonly">
          <p>
            The built-in demo workspace is shipped with the app and cannot be edited, rerun or deleted. To change settings,
            create your own workspace by uploading a dataset or starting from a sample.
          </p>
          <button
            type="button"
            className="btn btn-accent"
            disabled={!ws.canCreateWorkspace}
            title={
              ws.canCreateWorkspace
                ? "Upload a dataset or start from a sample"
                : "Your role is read-only — ask an organisation admin for editor access to add data"
            }
            onClick={() => {
              ws.closeSettings();
              ws.openWizard();
            }}
          >
            Add your data
          </button>
          {!ws.canCreateWorkspace && (
            <p className="settings-role-note">
              <Lock size={13} aria-hidden="true" /> Your role is read-only. Ask an organisation admin to upgrade you to editor
              before adding your own data.
            </p>
          )}
        </div>
      ) : (
        <div className="settings-body">
          {(formError || Object.keys(fieldErrors).length > 0) && (
            <div className="inline-alert error" role="alert">
              <AlertTriangle size={15} />
              <div>
                {formError && <strong>{formError}</strong>}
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
          {savedMsg && (
            <div className="inline-alert good" role="status">
              {savedMsg}
            </div>
          )}
          {detail?.needs_rerun && !trainingChanged && (
            <div className="inline-alert warn" role="status">
              <RefreshCw size={15} />
              <div>
                <strong>Results are from an older settings version.</strong> Rerun the analysis to apply the saved settings.
                <div>
                  <button type="button" className="btn btn-sm" onClick={rerunOnly} disabled={busy || saving !== null}>
                    {saving === "rerun" ? <Loader2 size={13} className="spin" /> : <RefreshCw size={13} />} Rerun now
                  </button>
                </div>
              </div>
            </div>
          )}
          {jobRunning && (
            <div className="inline-alert info" role="status">
              <Loader2 size={15} className="spin" />
              <span>An analysis is running for this workspace. Settings can be edited once it finishes.</span>
            </div>
          )}

          <section className="settings-section">
            <h3>General</h3>
            <div className="form-grid form-grid-2">
              <div className={`field ${fieldError("name") ? "has-error" : ""}`}>
                <label htmlFor="set-name">Workspace name</label>
                <input
                  id="set-name"
                  type="text"
                  maxLength={60}
                  value={form.name}
                  onChange={(e) => patch({ name: e.target.value })}
                />
                {fieldError("name") && <small className="field-error">{fieldError("name")}</small>}
              </div>
              <div className={`field ${fieldError("currency") ? "has-error" : ""}`}>
                <label htmlFor="set-currency">Display currency</label>
                <select id="set-currency" value={form.currency} onChange={(e) => patch({ currency: e.target.value })}>
                  {CURRENCY_OPTIONS.map((c) => (
                    <option key={c.code} value={c.code}>
                      {c.code} ({c.symbol.trim()}) — {c.name}
                    </option>
                  ))}
                </select>
                <small>Formatting only — no FX conversion is applied to your numbers.</small>
                {fieldError("currency") && <small className="field-error">{fieldError("currency")}</small>}
              </div>
            </div>
          </section>

          <section className="settings-section">
            <h3>Analysis defaults</h3>
            <div className="form-grid form-grid-2">
              <div className={`field ${fieldError("default_margin_pct") ? "has-error" : ""}`}>
                <label htmlFor="set-margin">Default gross margin (%)</label>
                <input
                  id="set-margin"
                  type="number"
                  min={1}
                  max={95}
                  step={1}
                  value={form.default_margin_pct}
                  onChange={(e) => patch({ default_margin_pct: Number(e.target.value) })}
                />
                <small>Pre-fills the pricing and targeting simulators.</small>
                {fieldError("default_margin_pct") && <small className="field-error">{fieldError("default_margin_pct")}</small>}
              </div>
              <div className={`field ${fieldError("default_horizon_weeks") ? "has-error" : ""}`}>
                <label htmlFor="set-sim-horizon">Simulator horizon (weeks, 1–52)</label>
                <input
                  id="set-sim-horizon"
                  type="number"
                  min={1}
                  max={52}
                  step={1}
                  value={form.default_horizon_weeks}
                  onChange={(e) => patch({ default_horizon_weeks: Number(e.target.value) })}
                />
                {fieldError("default_horizon_weeks") && <small className="field-error">{fieldError("default_horizon_weeks")}</small>}
              </div>
              <div className={`field ${fieldError("forecast_horizon_weeks") ? "has-error" : ""}`}>
                <label htmlFor="set-fc-horizon">Forecast horizon (weeks, 4–12)</label>
                <input
                  id="set-fc-horizon"
                  type="number"
                  min={4}
                  max={12}
                  step={1}
                  value={form.forecast_horizon_weeks}
                  onChange={(e) => patch({ forecast_horizon_weeks: Number(e.target.value) })}
                />
                {fieldError("forecast_horizon_weeks") && <small className="field-error">{fieldError("forecast_horizon_weeks")}</small>}
              </div>
              <div className={`field ${fieldError("outcome_months") ? "has-error" : ""}`}>
                <label htmlFor="set-outcome">Churn / CLV outcome window</label>
                <select
                  id="set-outcome"
                  value={form.outcome_months}
                  onChange={(e) => patch({ outcome_months: Number(e.target.value) })}
                >
                  <option value={12}>12 months (shortens to 6 if history is under 24 months)</option>
                  <option value={6}>6 months</option>
                </select>
                {fieldError("outcome_months") && <small className="field-error">{fieldError("outcome_months")}</small>}
              </div>
            </div>
          </section>

          <section className="settings-section">
            <h3>Data cleaning &amp; categories</h3>
            <div className="form-grid form-grid-2">
              <div className={`field ${fieldError("category_mode") ? "has-error" : ""}`}>
                <label htmlFor="set-catmode">Category derivation</label>
                <select
                  id="set-catmode"
                  value={form.category_mode}
                  onChange={(e) => patch({ category_mode: e.target.value })}
                >
                  <option value="auto">Auto — mapped column, else classify from product names</option>
                  <option value="mapped">Mapped category column only</option>
                  <option value="classifier">Classify from product names</option>
                </select>
                {fieldError("category_mode") && <small className="field-error">{fieldError("category_mode")}</small>}
              </div>
              <div className={`field ${fieldError("return_prefix") ? "has-error" : ""}`}>
                <label htmlFor="set-return-prefix">Return / cancellation invoice prefix</label>
                <input
                  id="set-return-prefix"
                  type="text"
                  maxLength={3}
                  value={form.return_prefix}
                  placeholder="Blank for none (e.g. C)"
                  onChange={(e) => patch({ return_prefix: e.target.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase() })}
                />
                <small>Order IDs starting with this prefix are treated as returns.</small>
                {fieldError("return_prefix") && <small className="field-error">{fieldError("return_prefix")}</small>}
              </div>
            </div>
            <div className="field field-check settings-check">
              <label>
                <input
                  type="checkbox"
                  checked={form.remove_exact_duplicates}
                  onChange={(e) => patch({ remove_exact_duplicates: e.target.checked })}
                />{" "}
                Remove exact duplicate order lines during cleaning
              </label>
              {fieldError("remove_exact_duplicates") && <small className="field-error">{fieldError("remove_exact_duplicates")}</small>}
            </div>
          </section>

          {trainingChanged && (
            <div className="inline-alert warn" role="status">
              <RefreshCw size={15} />
              <span>
                Some changed settings affect trained models (currency, horizon, outcome window, cleaning or categories). Save
                &amp; rerun to refresh results; until then the previous ready version stays available.
              </span>
            </div>
          )}

          <section className="settings-section danger-zone">
            <h3>
              <Trash2 size={15} /> Danger zone
            </h3>
            {ws.canDeleteActive ? (
              <>
                <p>
                  Deleting removes this workspace's uploaded data, settings and trained results {deleteScope}. The built-in
                  demo workspace is never affected. This cannot be undone.
                </p>
                <div className="delete-confirm">
                  <label htmlFor="set-delete">
                    Type <strong>{detail?.name}</strong> to confirm deletion
                  </label>
                  <div className="delete-row">
                    <input
                      id="set-delete"
                      type="text"
                      value={deleteInput}
                      onChange={(e) => setDeleteInput(e.target.value)}
                      placeholder={detail?.name ?? "Workspace name"}
                      autoComplete="off"
                      disabled={deleting || jobRunning}
                    />
                    <button
                      type="button"
                      className="btn btn-danger"
                      onClick={doDelete}
                      disabled={deleteInput.trim() !== detail?.name || deleting || jobRunning}
                      title={jobRunning ? "Wait for the running analysis to finish before deleting" : `Delete ${detail?.name}`}
                    >
                      {deleting ? <Loader2 size={14} className="spin" /> : <Trash2 size={14} />} Delete workspace
                    </button>
                  </div>
                  {jobRunning && <small>An analysis is running — deleting is disabled until it finishes.</small>}
                  {deleteError && (
                    <div className="inline-alert error" role="alert">
                      <AlertTriangle size={15} />
                      <span>{deleteError}</span>
                    </div>
                  )}
                </div>
              </>
            ) : (
              <p className="settings-role-note danger-locked">
                <Lock size={13} aria-hidden="true" /> You are signed in as {ws.activeRole ?? "viewer"} on this workspace. Only an
                organisation owner can delete it — ask an owner if it should be removed.
              </p>
            )}
          </section>
        </div>
      )}
    </Modal>
  );
}
