# RetailPulse — Operations Runbook

> Day-to-day commands for running, rebuilding, verifying, troubleshooting, backing up and deploying
> RetailPulse. Architecture and background: [PROJECT_HANDBOOK.md](PROJECT_HANDBOOK.md). Current
> state: [STATUS.md](STATUS.md).

All commands assume PowerShell from the project root unless a step changes directory. The default
backend is `http://127.0.0.1:8000`.

## 1. Routine health check (30 seconds)

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health | ConvertTo-Json -Depth 4
.\.venv\Scripts\python.exe backend\smoke_test.py
```

Expected: health `status: "ok"` with all five artifacts `true` and `scored_customers: 5852`; smoke
test finishes with `All smoke tests passed.` (24 PASS, 0 FAIL).

Optional assistant readiness check without printing provider/model:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/assistant/status |
  Select-Object configured, config_file, reason
```

## 2. Start / stop the app

| Goal | Command |
| --- | --- |
| Launch (foreground terminal) | `.\run.ps1` |
| Launch and force a fresh UI build | `.\run.ps1 -Build` |
| Launch on another port | `.\run.ps1 -Port 8080` |
| Double-click launch (new window + browser) | `run.bat` |
| Reuse a healthy server | Double-click `run.bat`; if `/api/health` answers on 8000 it only opens the browser |
| Stop foreground server | `Ctrl+C` in its terminal |
| Development hot reload | `.\dev.ps1` (backend `--reload` on 8000 + Vite on 5173) |

If a script is blocked by PowerShell execution policy:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run.ps1
# same wrapper works for .\dev.ps1 and .\pipeline.ps1
```

Find a process holding a port:

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
  Select-Object LocalAddress, LocalPort, OwningProcess
# stop the owning process only if you know it is the old RetailPulse server:
Stop-Process -Id <PID>
```

If the server was started detached, redirect logs to files (both are git-ignored):

```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 1> uvicorn.out.log 2> uvicorn.err.log
```

## 3. Fresh-machine setup

1. Install **Python 3.11+** (with the `py` launcher or `python` on PATH) and **Node.js 20+** (with
   npm). Git is needed to clone.
2. Clone and launch:

```powershell
git clone https://github.com/lavanyasangeeth22/final_project.git
cd final_project
.\run.ps1
```

`run.ps1` creates `.venv`, installs `backend/requirements.txt`, runs `npm install` if
`frontend/node_modules` is missing, builds the UI only if `frontend/dist/index.html` is missing or
`-Build` is passed, then serves the app. The 9 README screenshots and `frontend/dist` are already in
the repo, so no build is required for a first look.

Optional assistant key: copy `.env.example` to `.env` if `.env` does not exist yet (the backend also
creates it on first assistant call), set `AI_API_KEY`, save — no restart. See §5.

Manual (macOS/Linux or custom):

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd frontend && npm install && npm run build && cd ..
cd backend && python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 4. Rebuild procedures

### 4.1 Frontend

```powershell
# stop the server first if it is running
cd frontend
npm run build          # tsc -b && vite build -> dist/
cd ..
.\run.ps1
```

- `frontend/dist/` is tracked; commit the rebuilt `dist/` with the source changes.
- If you change the API base or deploy the frontend separately: set `VITE_API_BASE` before
  `npm run build` (same-origin is the default).
- For iterative UI work use `.\dev.ps1` and open <http://localhost:5173/> instead.

### 4.2 Data + models (full retrain)

```powershell
.\pipeline.ps1              # downloads raw data only if data\raw\online_retail_II.xlsx is absent
.\pipeline.ps1 -Download    # force fresh download from UCI
# then restart the backend so the in-memory caches reload the new artifacts:
# Ctrl+C the old server, then:
.\run.ps1
```

- Full run takes several minutes; Excel parsing of ~1.07M rows dominates.
- Outputs refreshed: `data/processed/{transactions,weekly_category,customer_features,customer_modeling}.parquet`,
  `data/processed/eda_summary.json`, `backend/artifacts/{forecast,segments,churn_clv,elasticity}.json`,
  `backend/artifacts/customer_scores.parquet`.
- **Restart is mandatory** after retraining in a running server (`lru_cache` never invalidates).
  Verify with `/api/health`, smoke tests and spot-checks on pages; update README metrics/screenshots
  and [STATUS.md](STATUS.md) if outputs changed.
- Pipeline failure stops the script; the previous artifacts remain in place unless partially
  overwritten by the failed step, so keep a git-clean checkpoint before retraining.

### 4.3 Dependency changes

```powershell
# Python
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
# Frontend (after changing package.json / lockfile)
cd frontend; npm install; npm run build; cd ..
```

After ML-library upgrades, rerun the pipeline and compare holdout metrics. After any upgrade, run
build + smoke + browser checks before committing.

## 5. AI assistant configuration and key handling

Config lives in **`<project root>\.env`** (git-ignored). The backend reads it on every assistant
request and auto-creates it from `.env.example` if missing. Process environment variables
(`AI_PROVIDER`, `AI_API_KEY`, `AI_MODEL`, `AI_BASE_URL`) override `.env`.

### 5.1 Set or rotate a key

1. Open the project-root `.env` in a plain text editor.
2. Put the key after `AI_API_KEY=` (no spaces); set `AI_PROVIDER` (default `auto`), optionally
   `AI_MODEL` and `AI_BASE_URL` for gateways/custom models.
3. Save. No backend restart is needed — send a new message or reopen the assistant panel.

### 5.2 Clear the key (return to setup card)

Set `AI_API_KEY=` blank in `.env` and save. The next status call returns `configured: false` with a
reason; the assistant panel shows the setup card. The rest of the dashboard works normally.

### 5.3 Key safety rules

- Never commit `.env`; confirm with `git check-ignore -v .env` (should report `.gitignore:11:.env`).
- Never paste keys into issues, chat logs, screenshots, docs or smoke output.
- If a key is ever committed or shared, **rotate/revoke it immediately** with the provider; removing
  it from a later commit is not enough.
- If `.env` was force-added to the index: `git rm --cached .env` (keeps the local file), commit the
  removal, and rotate the key anyway.
- API status/chat responses never include the key, but `/api/assistant/status` does expose the local
  `config_path`, provider and model; do not expose that endpoint publicly.

### 5.4 Rotate provider / use local Ollama

- Set `AI_PROVIDER=ollama` (no key needed) for `http://localhost:11434/v1` default model `llama3.2`.
- Set `AI_PROVIDER=openai` (or leave `auto` for `sk-...` keys) plus `AI_BASE_URL` / `AI_MODEL` for
  OpenAI-compatible gateways. Do not print the key while testing.
- Provider defaults and aliases are listed in [PROJECT_HANDBOOK.md §5.1](PROJECT_HANDBOOK.md#51-ai-assistant-configuration-env).

## 6. Verification and QA procedures

```powershell
# 1. Type-check + production build
cd frontend; npm run build; cd ..

# 2. API smoke (backend running)
.\.venv\Scripts\python.exe backend\smoke_test.py

# 3. Health and artifact check
Invoke-RestMethod http://127.0.0.1:8000/api/health | ConvertTo-Json -Depth 4
```

- `smoke_test.py` accepts an alternate base URL as its first argument:
  `.\.venv\Scripts\python.exe backend\smoke_test.py http://127.0.0.1:8080`.
- It covers only the core analytics/simulator API, not `/api/assistant/*`.
- Browser QA: verify affected pages at 1440×1000, 1280×720, 1024×900, 768×1000 and 390×844 with
  DevTools console open (expected: no errors, no horizontal page overflow, no clipped tables).
- Assistant-specific checks: launcher opens/closes, header shows `Grounded in your data` (or
  `Not configured yet`), no provider/model text anywhere in the panel, setup card when key blank,
  suggestion chip → reply, multi-turn history, error bubble + retry, Escape close, chat persists
  across page navigation within the tab.

## 7. Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `running scripts is disabled on this system` | PowerShell execution policy | `powershell -NoProfile -ExecutionPolicy Bypass -File .\run.ps1` or double-click `run.bat` |
| `Port 8000 is already in use` | Existing backend | Stop the owning process (§2) or use `.\run.ps1 -Port 8080`; `run.bat` reuses a healthy server |
| `Virtual environment missing` | `.venv` not created | Run `.\run.ps1` once, or create manually (§3) |
| `py` / `python` not found | Python not installed or not on PATH | Install Python 3.11+, enable `py` launcher/PATH, reopen terminal |
| `npm` not found / `node_modules` install fails | Node.js missing or broken install | Install Node 20+, reopen terminal, `cd frontend; npm install` |
| Frontend build fails | TypeScript error or bad lock/node_modules | Read `tsc` error, fix source; or `cd frontend; npm ci; npm run build` |
| Blank page or 404 for JS/CSS after rebuild | Server running with old asset mount/cache or missing dist | Restart backend, hard refresh (Ctrl+F5), confirm `dist/index.html` references existing `dist/assets` files |
| UI still shows old sparkle logo or model text | Stale browser cache or stale build | Rebuild (`npm run build`), restart, hard refresh; confirm current `index-*.js` loaded in DevTools |
| API returns 500 / `FileNotFoundError` artifacts | Missing processed/artifact files or wrong working directory | Check `GET /api/health`; ensure `data/processed/*` and `backend/artifacts/*` exist; run from `backend` via `.\run.ps1`; rerun pipeline if needed |
| Numbers didn't change after `pipeline.ps1` | In-memory `lru_cache` in running server | Restart backend; hard refresh browser |
| `pipeline.ps1` download/extract fails | Network/URL issue or archive incomplete | Retry with network; or manually download the UCI Online Retail II zip, extract `online_retail_II.xlsx` into `data/raw/`, then run `.\pipeline.ps1` |
| Pipeline runs out of memory / very slow | 1.07M-row Excel parse and model fitting | Close other apps, ensure 64-bit Python, run from a terminal; it can take minutes |
| Assistant shows `Not configured yet` | Empty/missing key, wrong `.env` location or unknown provider | Edit project-root `.env`; check `AI_PROVIDER`, `AI_API_KEY`; process env overrides `.env`; save and retry — no restart |
| Assistant `HTTP 401` | Bad/expired key | Replace `AI_API_KEY`; check for accidental quotes/spaces; rotate if leaked |
| Assistant `HTTP 404` / model not found | Wrong model or base URL for provider | Check `AI_MODEL` / `AI_BASE_URL` against provider defaults; fix `.env`; retry |
| Assistant `HTTP 429` | Provider rate limit or credit exhausted | Wait, check billing/credits, or switch provider/key |
| Assistant `HTTP 502/503/504` or connection error | Provider/network down, wrong base URL, or slow reply (>75 s) | Verify internet and `AI_BASE_URL`; try again; check local Ollama is running on 11434 if used |
| Error banner mentions a provider/model | Provider error text is surfaced as diagnostic; normal header hides it | Expected diagnostic behaviour; panel header/status never displays provider/model |
| `This conversation is too long` / 400 validation | Backend history/char limits exceeded or last message not from user | Close/reopen panel or clear browser session data (key `rp-assistant-chat-v1`); start a new chat |
| Chat history not cleared between tests | Stored in tab `sessionStorage` | Close tab / clear site data for `127.0.0.1:8000`; key `rp-assistant-chat-v1` |
| CORS error when frontend runs on another origin | API CORS or wrong base URL | Serve via FastAPI same origin, or set `VITE_API_BASE` and tighten `allow_origins` in `backend/app/main.py` |
| Smoke test fails to connect | Backend not running or wrong URL/port | Start server; pass base URL argument; check port |
| `.env` shows in `git status` | `.gitignore` changed or file force-added | `git check-ignore -v .env`; restore `.gitignore`; if tracked use `git rm --cached .env` and rotate key |

## 8. Backup and restore

| Asset | Backup / restore |
| --- | --- |
| Source, docs, UI build | Git (`origin` on GitHub); clone or `git pull` |
| Processed data + artifacts + `frontend/dist` | Tracked in Git; restore with `git checkout -- data/processed backend/artifacts frontend/dist` |
| Raw UCI dataset | Not tracked; re-download with `.\pipeline.ps1 -Download` (network) or copy `data/raw/online_retail_II.xlsx` (plus optional zip) from backup |
| `.env` (AI key) | Not tracked; keep a secure offline copy (password manager) or re-enter the key from the provider. Never email/commit it |
| Browser chat history | Ephemeral tab `sessionStorage`; nothing to back up |
| Local uploaded/sample workspace data | Lives under `data/workspaces/` (git-ignored, includes `staging/`, `versions/`, `jobs/`); back up that directory separately and keep it out of Git |
| `.gstack/` local QA artifacts | Git-ignored; safe to delete when not running browser QA |

Restore on a new machine: clone → optionally place `.env` securely → `.\run.ps1` → health + smoke.
If artifacts are missing or you changed pipeline code, rerun `.\pipeline.ps1` and restart.

## 9. Deployment checklist (local/staging; no live hosted deployment yet)

The repo has **GitHub Actions CI** (`.github/workflows/ci.yml`: frontend build, pytest, API smoke
test) plus Phase 2 M1-M2 hosting config (`api/index.py`, `vercel.json`, Supabase migration and auth
code), but **no Dockerfile, live Supabase/Vercel deployment or hosted-mode E2E** yet. For a local or
staging host, treat this as the minimum checklist:

1. **Never expose `RP_AUTH_MODE=local` (the default) with private data.** Local mode has no
   authentication, CORS `*`, open `/docs` and `/api/assistant/status` reveals a local config path;
   keep it on localhost/VPN only. For any shared host set `RP_AUTH_MODE=supabase` (or `required`),
   `SUPABASE_URL`, `SUPABASE_ANON_KEY` (plus `SUPABASE_SERVICE_ROLE_KEY` for `required` / RBAC and
   audit writes), and a comma-separated `RP_ALLOWED_ORIGINS` allow-list. In hosted modes `/docs`,
   `/redoc` and `/openapi.json` return 404 and assistant status is redacted. Use TLS so the
   `sb-access-token` cookie is `Secure` (only set `RP_INSECURE_COOKIES=1` for plain-HTTP localhost
   testing). Hosted mode is verified against mocked/fake Supabase only - validate against a real
   Supabase project before trusting it with third-party data.
2. **Build:** run the frontend build, pytest and smoke tests at the commit you deploy; deploy the
   tracked `frontend/dist` and `backend/artifacts`, `data/processed`.
3. **Process:** run `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` from `backend/`
   under a process manager (e.g. systemd/NSSM/supervisor) behind nginx/Caddy/IIS reverse proxy at
   the domain root (no subpath/base-path config exists in Vite). One worker is sufficient for local
   mode; multiple workers share workspace files under `data/workspaces/` but each has its own
   in-process artifact caches and job registry.
4. **Files/permissions:** make the app directory and `.env` readable only by the service account;
   do not expose `.env`, `.git`, `data/raw` or logs via the web server. Uploaded/sample workspace
   files live under `data/workspaces/` on the host's local disk (the M1 Supabase Storage adapter is
   not wired into the workspace store yet). Pre-create `.env` if you do not want it auto-created.
5. **Secrets:** set `AI_*` via process environment or protected `.env`; never bake keys into images
   or static files. Keep `SUPABASE_SERVICE_ROLE_KEY` server-side only (never in `VITE_*` or tracked
   files). Rotate on suspected exposure.
6. **Health/monitoring:** probe `GET /api/health`; watch the server log; alert on non-200 or provider
   errors (assistant failures do not affect the rest of the dashboard).
7. **Backups/rollback:** retain previous Git commit/artifact build; roll back by redeploying the
   prior commit and restarting.
8. **Privacy/licence:** confirm UCI dataset terms and any uploaded-data obligations before hosting;
   keep auth/RBAC/TLS/data-isolation in place before serving third-party customer data. RLS policies
   in `supabase/migrations/0001_phase2_schema.sql` have not been exercised against live Postgres.
9. **Static hosting alternative:** the React build can be hosted separately only if `VITE_API_BASE`
   points at the API and hosted CORS is restricted via `RP_ALLOWED_ORIGINS`; the default supported
   deployment is same-origin from FastAPI.

## 10. Rollback

- **Code/UI/artifacts:** redeploy or reset to a known-good commit (`git revert <bad-commit>` for a
  forward fix, or `git checkout <good-commit> -- <paths>` for specific files), rebuild if needed,
  restart, then run health + smoke tests. Avoid destructive `git reset --hard` unless you have
  confirmed no local work would be lost.
- **Pipeline outputs:** restore the tracked `data/processed` and `backend/artifacts` from the good
  commit, restart the server.
- **AI config:** restore previous `.env` from secure backup or re-enter the key; no restart required.
- **Browser-only issues:** hard refresh; close tab to clear session chat; verify current bundle hash.

## 11. Upgrading and maintenance cadence

- **Dependencies:** review pinned Python/Node versions periodically; update lock/requirements,
  rebuild, rerun pipeline if ML libraries change, smoke + browser QA, commit `frontend/dist` and docs.
- **Docs:** update [STATUS.md](STATUS.md) every release; handbook for requirement/architecture/API/
  model changes; runbook for operational changes; README + `docs/screenshots` for visible changes.
- **Data/licence:** re-check the UCI source link and dataset terms before redistribution.
- **Security:** periodically verify `.env` remains ignored and no secrets exist in tracked files
  (`git grep -n "AI_API_KEY=" -- . ':!.env.example'` should show no real key; never print `.env`).
- **Phase 1 workspaces & jobs:** uploaded/sample workspaces store processed data, artifacts and job
  logs under `data/workspaces/<id>/`. Staged uploads live under `data/workspaces/staging/` and expire
  automatically. Restarting the server marks any left-over `running`/`queued` jobs as failed so they
  can be retried cleanly. Delete a workspace via the UI Settings modal or `DELETE /api/workspaces/{id}`.
- **Automated backend tests:** install `backend/requirements-dev.txt` (`pytest`, `httpx`) and run
  `.\.venv\Scripts\python.exe -m pytest backend\tests -q` (125 tests, including the 40-case mocked
  Supabase auth/RBAC + staged-upload isolation matrix in `backend/tests/test_phase2_m2.py`).
