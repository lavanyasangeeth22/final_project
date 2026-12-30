"""Preflight and live-verification script for RetailPulse Phase 2 hosted stack.

Checks local environment configuration, live Supabase (Auth, PostgREST schema
0001 + 0002, Storage buckets), GitHub Actions workflow dispatch readiness, and
an optional deployed app URL (/api/healthz, /api/readyz, /api/docs hidden).

Usage:
    python backend/verify_hosted.py
    python backend/verify_hosted.py --app-url https://your-app.vercel.app
    python backend/verify_hosted.py --generate-secret
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_TABLES = (
    "organisations",
    "memberships",
    "workspaces",
    "workspace_versions",
    "jobs",
    "invitations",
    "audit_events",
)

REQUIRED_BUCKETS = (
    "retailpulse-artifacts",
    "retailpulse-uploads",
)


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ and value:
            os.environ[key] = value


def _http_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> tuple[int, Any]:
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(body) if body else None
            except json.JSONDecodeError:
                return resp.status, body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(body) if body else None
        except json.JSONDecodeError:
            return exc.code, body


def _record(results: list[tuple[str, bool, str]], name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {name}: {detail}")


def check_env(results: list[tuple[str, bool, str]]) -> dict[str, str]:
    cfg = {
        "RP_AUTH_MODE": os.getenv("RP_AUTH_MODE", "").strip(),
        "RP_STORAGE_MODE": os.getenv("RP_STORAGE_MODE", "").strip(),
        "RP_JOB_MODE": os.getenv("RP_JOB_MODE", "").strip(),
        "SUPABASE_URL": os.getenv("SUPABASE_URL", "").strip().rstrip("/"),
        "SUPABASE_ANON_KEY": os.getenv("SUPABASE_ANON_KEY", "").strip(),
        "SUPABASE_SERVICE_ROLE_KEY": os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip(),
        "RP_GITHUB_TOKEN": (os.getenv("RP_GITHUB_TOKEN") or os.getenv("GITHUB_TOKEN") or "").strip(),
        "RP_GITHUB_REPOSITORY": (
            os.getenv("RP_GITHUB_REPOSITORY") or os.getenv("GITHUB_REPOSITORY") or ""
        ).strip(),
        "RP_GITHUB_WORKFLOW": os.getenv("RP_GITHUB_WORKFLOW", "train-workspace.yml").strip(),
        "RP_WORKER_SECRET": os.getenv("RP_WORKER_SECRET", "").strip(),
    }

    missing = [
        k
        for k in (
            "SUPABASE_URL",
            "SUPABASE_ANON_KEY",
            "SUPABASE_SERVICE_ROLE_KEY",
            "RP_GITHUB_TOKEN",
            "RP_GITHUB_REPOSITORY",
            "RP_WORKER_SECRET",
        )
        if not cfg[k]
    ]
    if missing:
        _record(results, "Env credentials", False, f"Missing: {', '.join(missing)}")
    else:
        _record(results, "Env credentials", True, "All required hosted keys are set")

    modes_ok = (
        cfg["RP_AUTH_MODE"] in {"supabase", "required"}
        and cfg["RP_STORAGE_MODE"] == "supabase"
        and cfg["RP_JOB_MODE"] in {"github", "durable", "postgres"}
    )
    _record(
        results,
        "Hosted modes",
        modes_ok,
        f"AUTH={cfg['RP_AUTH_MODE'] or 'unset'}, STORAGE={cfg['RP_STORAGE_MODE'] or 'unset'}, JOB={cfg['RP_JOB_MODE'] or 'unset'}",
    )
    return cfg


def check_supabase(cfg: dict[str, str], results: list[tuple[str, bool, str]]) -> None:
    base = cfg["SUPABASE_URL"]
    anon = cfg["SUPABASE_ANON_KEY"]
    service = cfg["SUPABASE_SERVICE_ROLE_KEY"]
    if not (base and anon and service):
        _record(results, "Supabase checks", False, "Skipped (SUPABASE_URL/ANON_KEY/SERVICE_ROLE_KEY missing)")
        return

    # 1. Auth settings endpoint
    status, data = _http_json(
        f"{base}/auth/v1/settings",
        headers={"apikey": anon},
    )
    _record(
        results,
        "Supabase Auth (/auth/v1/settings)",
        status == 200,
        f"HTTP {status}" + ("" if status == 200 else f" ({data})"),
    )

    # 2. PostgREST tables (0001 + 0002)
    rest_headers = {
        "apikey": service,
        "Authorization": f"Bearer {service}",
    }
    for table in REQUIRED_TABLES:
        if table == "jobs":
            cols = "id,error_stage"
        elif table == "memberships":
            cols = "org_id,user_id"
        else:
            cols = "id"
        t_status, t_data = _http_json(
            f"{base}/rest/v1/{table}?select={cols}&limit=1",
            headers=rest_headers,
        )
        _record(
            results,
            f"Supabase table public.{table}",
            t_status == 200,
            f"HTTP {t_status}" + ("" if t_status == 200 else f" ({t_data})"),
        )

    # 3. Storage buckets
    b_status, b_data = _http_json(
        f"{base}/storage/v1/bucket",
        headers=rest_headers,
    )
    if b_status == 200 and isinstance(b_data, list):
        by_name = {b.get("name"): b for b in b_data if isinstance(b, dict)}
        for bucket in REQUIRED_BUCKETS:
            info = by_name.get(bucket)
            ok = info is not None and not info.get("public", True)
            detail = "present (private)" if ok else ("public (must be private!)" if info else "missing")
            _record(results, f"Supabase bucket {bucket}", ok, detail)
    else:
        _record(results, "Supabase Storage buckets", False, f"HTTP {b_status} ({b_data})")


def check_github(cfg: dict[str, str], results: list[tuple[str, bool, str]]) -> None:
    token = cfg["RP_GITHUB_TOKEN"]
    repo = cfg["RP_GITHUB_REPOSITORY"]
    workflow = cfg["RP_GITHUB_WORKFLOW"]
    if not (token and repo):
        _record(results, "GitHub Actions workflow", False, "Skipped (RP_GITHUB_TOKEN or RP_GITHUB_REPOSITORY missing)")
        return

    status, data = _http_json(
        f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "RetailPulse-VerifyHosted",
        },
    )
    ok = status == 200 and isinstance(data, dict) and data.get("state") == "active"
    detail = f"HTTP {status}, state={data.get('state') if isinstance(data, dict) else data}"
    _record(results, f"GitHub workflow {repo}/{workflow}", ok, detail)


def check_app(app_url: str, results: list[tuple[str, bool, str]]) -> None:
    base = app_url.rstrip("/")
    for path, expected in (("/api/healthz", 200), ("/api/readyz", 200), ("/api/docs", 404)):
        status, data = _http_json(f"{base}{path}")
        _record(results, f"App {path}", status == expected, f"HTTP {status} (expected {expected}): {data}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify RetailPulse hosted stack readiness.")
    parser.add_argument("--app-url", help="Optional deployed Vercel/app base URL to probe")
    parser.add_argument(
        "--generate-secret",
        action="store_true",
        help="Print a fresh random RP_WORKER_SECRET value and exit",
    )
    args = parser.parse_args()

    if args.generate_secret:
        print(f"RP_WORKER_SECRET={secrets.token_urlsafe(32)}")
        return 0

    _load_dotenv(ROOT / ".env")
    results: list[tuple[str, bool, str]] = []
    cfg = check_env(results)
    check_supabase(cfg, results)
    check_github(cfg, results)
    if args.app_url:
        check_app(args.app_url, results)

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nSummary: {passed}/{total} checks passed.")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
