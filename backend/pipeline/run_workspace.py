"""RetailPulse Phase 1 - background workspace pipeline runner (subprocess entry point).

Usage (launched by the API's job manager, not by hand)::

    python backend/pipeline/run_workspace.py --workspace ws_ab12cd34ef --job job_1234567890ab

Reads the workspace's stored canonical order lines and config, runs step 01
(prepare) and step 02 (train) into ``versions/<version>/`` and only then
atomically publishes ``active_version`` in ``workspace.json``.  On failure the
previous active version stays active and the job + workspace records are marked
with a concise, user-safe error (traceback goes to the job log only).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any

_PIPELINE_DIR = Path(__file__).resolve().parent
_APP_DIR = _PIPELINE_DIR.parent / "app"
for _p in (str(_PIPELINE_DIR), str(_APP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pandas as pd  # noqa: E402

import workspaces as ws  # noqa: E402
from common import PipelineConfig, PipelineError  # noqa: E402


def _load_module(name: str, filename: str):
    path = _PIPELINE_DIR / filename
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:  # pragma: no cover
        raise RuntimeError(f"Could not load pipeline module {filename}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prepare_mod = _load_module("rp_prepare_data", "01_prepare_data.py")
train_mod = _load_module("rp_train_models", "02_train_models.py")


def _safe_error(exc: BaseException) -> str:
    """Concise, path-free message safe to show in the UI."""
    msg = str(exc) or type(exc).__name__
    root = str(ws.ROOT)
    for variant in (root, root.replace("\\", "/")):
        msg = msg.replace(variant, "<project>")
    msg = " ".join(msg.split())
    return msg[:320]


def _read_job(path: Path) -> dict[str, Any]:
    return ws.read_json(path)


def _write_job(path: Path, job: dict[str, Any]) -> None:
    job["updated_at"] = ws.now_iso()
    ws.atomic_write_json(path, job)


def _update_workspace_failure(meta: dict[str, Any], message: str) -> None:
    prev_ready = bool(meta.get("active_version"))
    meta["last_error"] = message
    meta["active_job_id"] = None
    meta["last_failed_job_id"] = meta.get("last_job_id")
    if prev_ready:
        meta["state"] = ws.compute_ready_state(meta.get("manifest") or {})
    else:
        meta["state"] = "failed"
    ws.save_workspace(meta)


def run(workspace_id: str, job_id: str) -> int:
    wdir = ws.workspace_dir(workspace_id)
    job_path = ws.jobs_dir(workspace_id) / f"{job_id}.json"
    if not job_path.is_file():
        print(f"[runner] job file missing: {job_id}", flush=True)
        return 2
    job = _read_job(job_path)
    meta = ws.load_workspace(workspace_id)
    version = job.get("version") or ws.next_version_name(workspace_id)
    processed_dir, artifacts_dir = ws.version_dirs(workspace_id, version)
    processed_dir.mkdir(parents=True, exist_ok=True)
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    started = ws.now_iso()
    job.update({"state": "running", "stage": "validating", "progress": 2,
                "message": "Validating stored order lines and configuration", "started_at": started, "error": None})
    _write_job(job_path, job)
    meta["state"] = "running"
    meta["active_job_id"] = job_id
    meta["last_job_id"] = job_id
    meta["last_job_version"] = version
    ws.save_workspace(meta)

    current_stage = "validating"

    def progress(stage: str, pct: int, message: str = "") -> None:
        nonlocal current_stage
        current_stage = stage or current_stage
        j = _read_job(job_path)
        j["stage"] = current_stage
        j["progress"] = int(max(0, min(99, pct)))
        j["message"] = message or j.get("message") or ""
        _write_job(job_path, j)
        print(f"[{current_stage} {pct:3d}%] {message}", flush=True)

    t0 = time.time()
    try:
        source = wdir / "source" / "normalized.parquet"
        if not source.is_file():
            raise PipelineError("This workspace has no stored order lines. Upload the file again.")
        raw = pd.read_parquet(source)
        norm_report = ws.read_json(wdir / "source" / "normalize_report.json") if (wdir / "source" / "normalize_report.json").is_file() else {}
        cfg = PipelineConfig.from_meta(meta)
        print(f"[runner] workspace={workspace_id} version={version} rows={len(raw)} currency={cfg.currency} "
              f"horizon={cfg.forecast_horizon_weeks} outcome_months={cfg.outcome_months} demo={cfg.is_demo}", flush=True)

        info = prepare_mod.prepare_data(raw, cfg, processed_dir, norm_report, progress=progress)
        del raw
        plan = train_mod.train_all(processed_dir, artifacts_dir, cfg, info, progress=progress)

        # ---- atomic publish ---------------------------------------------------
        progress("finalizing", 97, "Publishing the new analysis version")
        # Re-read metadata right before publishing (a PATCH may have changed display prefs).
        fresh = ws.load_workspace(workspace_id)
        fresh_config = fresh.get("config") or meta.get("config") or {}
        fresh["active_version"] = version
        fresh["latest_version"] = version
        fresh["manifest"] = plan
        fresh["trained_config"] = ws.training_config(fresh_config)
        fresh["windows"] = info.get("windows")
        fresh["categories"] = info.get("categories")
        fresh["counts"] = info.get("counts")
        fresh["quality"] = info.get("quality")
        fresh["module_availability"] = plan
        fresh["state"] = ws.compute_ready_state(plan)
        fresh["last_error"] = None
        fresh["active_job_id"] = None
        fresh["last_job_id"] = job_id
        fresh["last_job_version"] = version
        fresh["trained_at"] = ws.now_iso()
        fresh["categories_mode"] = info.get("category_mode")
        fresh["pruned_versions"] = ws.prune_versions(workspace_id, version)
        fresh["updated_at"] = ws.now_iso()
        ws.atomic_write_json(ws.workspace_meta_path(workspace_id), fresh)
        ws.invalidate_cache(workspace_id)

        j = _read_job(job_path)
        j.update({
            "state": "succeeded", "stage": "done", "progress": 100,
            "message": "Analysis complete — workspace is ready", "version": version,
            "finished_at": ws.now_iso(), "error": None,
            "result": {
                "state": fresh["state"],
                "modules_summary": ws.modules_summary(plan),
                "warnings": ws.manifest_warnings(plan),
                "counts": info.get("counts"),
                "duration_s": round(time.time() - t0, 1),
            },
        })
        _write_job(job_path, j)
        print(f"[runner] done in {time.time() - t0:.1f}s -> {version} state={fresh['state']}", flush=True)
        return 0
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        if isinstance(exc, PipelineError):
            message = _safe_error(exc)
        elif current_stage in ("validating", "cleaning", "features"):
            message = f"Could not prepare your data: {_safe_error(exc)}"
        else:
            message = f"Analysis failed during {current_stage}: {_safe_error(exc)}"
        try:
            fresh = ws.load_workspace(workspace_id)
            fresh["last_job_id"] = job_id
            _update_workspace_failure(fresh, message)
            ws.invalidate_cache(workspace_id)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        try:
            j = _read_job(job_path)
            j.update({
                "state": "failed", "stage": current_stage, "message": message,
                "error": message, "error_stage": current_stage,
                "finished_at": ws.now_iso(), "version": version,
            })
            _write_job(job_path, j)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        print(f"[runner] FAILED at {current_stage}: {message}", flush=True)
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the RetailPulse workspace pipeline job")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--job", required=True)
    args = parser.parse_args()
    raise SystemExit(run(args.workspace, args.job))


if __name__ == "__main__":
    main()
