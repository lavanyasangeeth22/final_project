"""Apply RetailPulse Supabase SQL migrations via the Supabase Management API.

Requires SUPABASE_URL and SUPABASE_ACCESS_TOKEN in environment or .env.
Executes supabase/migrations/0001_phase2_schema.sql and 0002_hosted_jobs.sql
in order against https://api.supabase.com/v1/projects/<ref>/database/query.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = (
    ROOT / "supabase" / "migrations" / "0001_phase2_schema.sql",
    ROOT / "supabase" / "migrations" / "0002_hosted_jobs.sql",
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


def _project_ref(supabase_url: str) -> str:
    host = urllib.parse.urlparse(supabase_url).hostname or ""
    return host.split(".", 1)[0]


def _run_sql(ref: str, token: str, sql: str) -> tuple[int, str]:
    url = f"https://api.supabase.com/v1/projects/{ref}/database/query"
    payload = json.dumps({"query": sql}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "RetailPulse-Migrations",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30.0) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")


def main() -> int:
    _load_dotenv(ROOT / ".env")
    supabase_url = os.getenv("SUPABASE_URL", "").strip()
    token = os.getenv("SUPABASE_ACCESS_TOKEN", "").strip()
    if not supabase_url or not token:
        print("ERROR: SUPABASE_URL and SUPABASE_ACCESS_TOKEN must be set in .env or environment.")
        return 1

    ref = _project_ref(supabase_url)
    if not ref:
        print(f"ERROR: Could not extract project ref from SUPABASE_URL={supabase_url!r}")
        return 1

    for path in MIGRATIONS:
        if not path.is_file():
            print(f"ERROR: Missing migration file {path}")
            return 1
        sql = path.read_text(encoding="utf-8")
        print(f"Applying {path.name} to project {ref}...")
        status, body = _run_sql(ref, token, sql)
        if 200 <= status < 300:
            print(f"[PASS] {path.name}: HTTP {status}")
        else:
            print(f"[FAIL] {path.name}: HTTP {status} -> {body}")
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
