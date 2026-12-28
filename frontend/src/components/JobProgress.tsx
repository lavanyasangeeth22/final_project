import { AlertTriangle, Check, Loader2, RefreshCw, RotateCw } from "lucide-react";
import type { JobInfo } from "../types";

const STAGES: { key: string; label: string; detail: string }[] = [
  { key: "queued", label: "Queued", detail: "Waiting for an analysis slot" },
  { key: "validating", label: "Validate", detail: "Checking order lines and settings" },
  { key: "cleaning", label: "Clean", detail: "Removing returns, duplicates and non-product rows" },
  { key: "features", label: "Features", detail: "Building weekly demand and customer tables" },
  { key: "forecast", label: "Forecast", detail: "Training and backtesting demand models" },
  { key: "segments", label: "Segments", detail: "Scoring RFM and choosing cluster count" },
  { key: "churn_clv", label: "Churn & CLV", detail: "Training churn and lifetime-value models" },
  { key: "elasticity", label: "Elasticity", detail: "Estimating category price sensitivity" },
  { key: "finalizing", label: "Finalise", detail: "Publishing the new analysis version" },
  { key: "done", label: "Done", detail: "Workspace is ready" },
];

function stageIndex(stage?: string | null): number {
  const i = STAGES.findIndex((s) => s.key === stage);
  return i >= 0 ? i : 0;
}

export default function JobProgress({
  job,
  workspaceName,
  state,
  error,
  onRetry,
  retrying = false,
  retryDisabledReason,
  onOpen,
  compact = false,
}: {
  job: JobInfo | null;
  workspaceName?: string;
  state?: string;
  error?: string | null;
  onRetry?: () => void | Promise<void>;
  retrying?: boolean;
  retryDisabledReason?: string;
  onOpen?: () => void;
  compact?: boolean;
}) {
  const failed = job?.state === "failed" || state === "failed";
  const succeeded = job?.state === "succeeded" || state === "ready" || state === "ready_with_warnings";
  const progress = Math.max(0, Math.min(100, Number(job?.progress ?? (succeeded ? 100 : 0))));
  const currentStage = failed ? job?.error_stage || job?.stage || "queued" : succeeded ? "done" : job?.stage || (state === "queued" ? "queued" : "validating");
  const currentIdx = stageIndex(currentStage);
  const failureMessage = error || job?.error || job?.message || "The analysis did not finish.";
  const stageLabel = STAGES[currentIdx]?.label ?? currentStage;

  return (
    <section className={`job-progress ${compact ? "is-compact" : ""} ${failed ? "is-failed" : succeeded ? "is-done" : ""}`} aria-live="polite">
      <div className="job-progress-head">
        <div>
          <div className="job-progress-kicker">{failed ? "Analysis failed" : succeeded ? "Analysis complete" : "Analysis in progress"}</div>
          <h2 className="job-progress-title">{workspaceName ? `“${workspaceName}”` : "Your workspace"}</h2>
          <p className="job-progress-msg">
            {failed ? failureMessage : succeeded ? "Your workspace is ready to explore." : job?.message || "Starting the analysis…"}
          </p>
        </div>
        {!failed && !succeeded && <Loader2 size={26} className="spin job-progress-spin" aria-hidden="true" />}
        {failed && (
          <span className="job-progress-fail-icon" aria-hidden="true">
            <AlertTriangle size={24} />
          </span>
        )}
        {succeeded && (
          <span className="job-progress-ok-icon" aria-hidden="true">
            <Check size={24} />
          </span>
        )}
      </div>

      <div
        className="job-bar"
        role="progressbar"
        aria-label="Analysis progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(failed ? job?.progress ?? progress : progress)}
      >
        <div
          className="job-bar-fill"
          style={{ width: `${Math.max(failed ? 4 : 2, progress)}%` }}
        />
      </div>
      <div className="job-progress-meta">
        <span>
          {failed ? `Stopped at ${stageLabel}` : succeeded ? "All stages complete" : `${stageLabel} · ${STAGES[currentIdx]?.detail}`}
        </span>
        <strong>{Math.round(progress)}%</strong>
      </div>

      <ol className="job-stages" aria-label="Analysis stages">
        {STAGES.filter((s) => s.key !== "done").map((s, i) => {
          const done = succeeded || i < currentIdx;
          const active = !failed && !succeeded && i === currentIdx;
          const stageFailed = failed && (s.key === currentStage || (currentIdx === 0 && i === 0));
          return (
            <li key={s.key} className={`job-stage ${done ? "done" : ""} ${active ? "active" : ""} ${stageFailed ? "failed" : ""}`}>
              <span className="job-stage-dot" aria-hidden="true">
                {done ? <Check size={12} /> : stageFailed ? <AlertTriangle size={12} /> : active ? <RotateCw size={12} className="spin" /> : i + 1}
              </span>
              <span className="job-stage-label">{s.label}</span>
              {stageFailed && <span className="job-stage-flag">failed here</span>}
            </li>
          );
        })}
      </ol>

      {failed && (
        <div className="job-progress-actions">
          {onRetry && (
            <button type="button" className="btn btn-accent" onClick={() => onRetry()} disabled={retrying || !!retryDisabledReason} title={retryDisabledReason || "Run the analysis again"}>
              <RefreshCw size={14} className={retrying ? "spin" : ""} /> {retrying ? "Queuing retry…" : "Retry analysis"}
            </button>
          )}
          {retryDisabledReason && <span className="dl-reason">{retryDisabledReason}</span>}
          <span className="job-progress-note">
            Your previous ready version (if any) is kept. If the problem persists, check the data mapping or upload a corrected file.
          </span>
        </div>
      )}

      {succeeded && onOpen && (
        <div className="job-progress-actions">
          <button type="button" className="btn btn-accent" onClick={onOpen}>
            Open workspace
          </button>
        </div>
      )}

      {!failed && !succeeded && (
        <p className="job-progress-note">
          Progress is saved on the server, so you can reload this page or keep browsing the demo workspace while this runs.
        </p>
      )}
    </section>
  );
}
