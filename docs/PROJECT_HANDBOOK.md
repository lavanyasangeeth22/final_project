# RetailPulse — Project Handbook

> Master reference for understanding, running, verifying and extending RetailPulse from any machine.
> Companion documents: [Status & Roadmap](STATUS.md) · [Operations Runbook](RUNBOOK.md) ·
> [Phase 1 Specification](PHASE_1_SPEC.md) · [Documentation index](README.md) · [Root README](../README.md).

| | |
| --- | --- |
| **Product** | RetailPulse — Retail Analytics & Decision Simulator |
| **Code baseline** | `main` at `2d68b96` (pushed to `origin`) + uncommitted Phase 1 implementation |
| **Last reviewed** | 2026-12-28 |
| **Repository** | <https://github.com/lavanyasangeeth22/final_project> |
| **Default local URL** | <http://127.0.0.1:8000/> |
| **API docs (Swagger)** | <http://127.0.0.1:8000/docs> |
| **Data** | UCI Online Retail II (UK online gift retailer, Dec 2009 – Dec 2011) |

---

## 1. Product overview

### 1.1 What RetailPulse is

RetailPulse is a full-stack **retail analytics and decision-support dashboard**. It turns two years
of transaction history into six connected views: business overview, weekly demand forecast, customer
segments, churn risk and customer lifetime value (CLV), two what-if simulators, and model
documentation. A floating **Pulse AI** assistant can answer plain-English questions grounded in the
same computed numbers.

Everything shown in the app is derived from real computed artifacts in `data/processed/` and
`backend/artifacts/` — there is no placeholder chart data.

### 1.2 Business questions it answers

| Question | Page | Route |
| --- | --- | --- |
| Where are we now? | Overview — KPIs, trends, category/country mix, buying patterns, top products | `/` |
| What will the next 8 weeks look like? | Demand Forecast — weekly history, 12-week backtest, 8-week forecast with 80% band | `/forecast` |
| Who are our customers? | Customer Segments — K-Means segments on recency/frequency/monetary with actions | `/segments` |
| Who is leaving, who is valuable, who should we win back? | Churn & CLV — churn comparison/calibration, risk bands, predicted CLV, customer explorer, priority targets | `/churn-clv` |
| What happens if we change prices or run a campaign? | Decision Simulator — Pricing & Promo and Campaign Targeting tabs | `/simulator` |
| Can we trust these numbers and what are the limits? | Model Insights — methods, holdouts, features, limitations | `/insights` |
| "Just tell me what matters" | Pulse AI assistant on every page | bottom-right launcher |

### 1.3 Who uses it and how

| User | Main need | Typical session |
| --- | --- | --- |
| Owner / commercial manager | Quick, non-technical health check | Overview → ask Pulse AI "what are the top 3 things to act on?" |
| Marketing / CRM manager | Retention, segmentation, campaign budget | Segments → Churn & CLV → Simulator (Campaign Targeting) to compare targeted vs blanket discount |
| Pricing / finance analyst | Margin and discount decisions | Simulator (Pricing & Promo) → optimizer, margin and horizon changes → Insights elasticity |
| Demand planner / operations | Stock and staffing signals | Forecast, per-category accuracy, prediction band caveats |
| Data analyst / student / consultant | Audit, learn, reuse the pipeline | Model Insights, pipeline scripts, reproducibility notes |

**Realistic use today - local demo + bring-your-own-data + hosted auth/RBAC/durability:** the bundled
**UCI Online Retail II** dataset stays the read-only default `demo` workspace, and Phase 1 ships
workspaces for your own CSV/Excel exports and three synthetic sample datasets (see
[PHASE_1_SPEC.md](PHASE_1_SPEC.md)). The default `RP_AUTH_MODE=local` / `RP_STORAGE_MODE=local` /
`RP_JOB_MODE=local` remains single-user without authentication for laptop use, CI and demos. Phase 2
M2 adds optional hosted mode (`RP_AUTH_MODE=supabase` or `required`): Supabase Auth sign-in,
organisations, account management (create/rename organisation, member roles and removal, single-use
hashed invitation links opened at `/invite/<token>` with no automatic email, owner-only ownership
transfer) and role-gated workspaces (`viewer < editor < admin < owner`) while the `demo` stays
public and read-only. M3 adds password reset/confirmation resend/refresh-cookie auto-refresh, a
Supabase Storage mirror for workspace versions/source/meta and staged uploads
(`RP_STORAGE_MODE=supabase`), and a durable Postgres job queue + GitHub Actions worker
(`RP_JOB_MODE=github`, migration `0002_hosted_jobs.sql`, `backend/worker/run_remote_job.py`) with
cancel/retry/stale recovery plus `/api/healthz`, `/api/readyz`, CSP/security headers and Origin
checks. Hosted mode has been verified against mocked/fake Supabase only, not a live deployment.

### 1.4 What it is not

- Not a live shop system: it does not place orders, send emails, change prices or edit customer records.
- Not a guaranteed forecasting or causal-uplift engine: outputs are estimates; campaign lift is an
  explicit user assumption, not a fitted uplift model.
- Not a live-deployed multi-tenant service yet: hosted auth/RBAC code exists, but no real Supabase
  project or Vercel deployment has been connected. `RP_AUTH_MODE=local` has no authentication, open
  CORS and Swagger `/docs`, so never expose it publicly with private data.
- Not complete on collaboration/connectors yet: organisation deletion, share links, connectors and
  per-workspace AI config/streaming are later Phase 2 milestones (account management - org
  create/rename, members, invite links, ownership transfer - is built and covered by fake-Supabase
  tests + browser QA); invitations do not send email (share the link manually); Docker container
  assets are not built (hosted durability uses Supabase Storage + GitHub Actions instead).

---

## 2. Status at a glance

Live, dated detail lives in [STATUS.md](STATUS.md); this is the summary at the documentation baseline.

| Area | State |
| --- | --- |
| Six analytics pages and light-glass responsive UI | **Shipped and browser-verified** |
| Cleaning + training pipeline on UCI Online Retail II | **Shipped**; artifacts committed |
| Pricing/Promo and Campaign Targeting simulators | **Shipped**; smoke-checked |
| Customer explorer (filter/search/sort/drawer) | **Shipped**; smoke- and browser-checked |
| Pulse AI assistant (bring-your-own-key, `.env`, multiple providers) | **Shipped**; mock + live verified. UI hides provider/model names and shows a readiness status only. Redesigned navy ribbon-`P` mark. |
| API smoke test | **24/24 passing** (`backend/smoke_test.py`) + **154/154** `pytest backend/tests` passing |
| Bring-your-own-data: uploads, column mapping, workspaces, jobs, exports, samples | **Shipped** (`0d6e7d5`, polished `b53af2d`) - see [PHASE_1_SPEC.md](PHASE_1_SPEC.md) |
| Phase 2 M1-M2: schema/RLS, storage adapter, Vercel config, ML workflow, hosted auth/orgs/RBAC UI | **Shipped** (`fa3eda7` + `0737549`) - mocked/fake Supabase verified, no live deployment yet; see [PHASE_2_SPEC.md](PHASE_2_SPEC.md) |
| Phase 2 M3: Supabase Storage mirror, durable Postgres/GitHub Actions jobs + remote worker, cancel/retry/recovery, forgot/reset/resend/refresh auth, `/api/healthz` + `/api/readyz`, CSP/headers, Origin checks, cancel/retry UI | **Shipped (hosted durability)** - mocked/fake Supabase verified (`test_phase2_m3.py`), no live deployment yet; Docker assets NOT built |
| Account management: org create/rename, member roles/removal, invitation links, ownership transfer, org settings & invite UI | **Shipped** (`test_phase2_accounts.py` 15 tests + fake-Supabase browser QA); org deletion not built; invite emails not sent (manual link); live hosted QA blocked on credentials |
| Share links, connectors, AI streaming, benchmarks, public API, org deletion | **Not started** - Phase 2 M4-M7 / Phase 3 |
| CI/CD, container image, automated frontend tests | **GitHub Actions CI** (frontend build + 154-test pytest + smoke test) exists; no container image, Docker Compose stack or automated frontend tests yet |

Latest code change: Phase 2 M2 account management - organisation create/rename, member role changes
and removal, hashed single-use invitation links (`/invite/<token>`, 7-day expiry, no email sent),
owner-only ownership transfer, organisation settings / create-organisation / invitation UI.

---

## 3. Requirements

### 3.1 Runtime and tooling

| Component | Requirement | Verified environment at baseline |
| --- | --- | --- |
| OS / shell | Windows 10/11 for the included `.ps1`/`run.bat` launchers (PowerShell 5.1+); manual commands work on macOS/Linux | Windows 11 |
| Python | 3.11+ recommended; `run.ps1` creates `.venv` with `py -3` or `python` | `.venv` = Python 3.11.0 (`requirements.txt` pins recorded on 3.12) |
| Node.js | 20+ (needed for `npm install` / frontend build) | Node v26.1.0, npm 11.13.0 |
| Browser | Current Chrome/Edge/Firefox/Safari | Headless Chromium QA |
| Ports | `8000` backend/app; `5173` Vite dev server | 8000 |
| Network | Internet for first `pip`/`npm` installs, optional raw-data download, optional AI provider calls | — |
| Database / Docker | None required | — |
| Disk | Committed processed data is ~9 MB; raw Excel is ~44 MB (plus ~44 MB zip if downloaded); Python venv, `node_modules` and the raw dataset are git-ignored | — |

PowerShell may block local scripts; use `powershell -ExecutionPolicy Bypass -File .\run.ps1`
or double-click `run.bat`.

### 3.2 Python packages (`backend/requirements.txt`)

| Package | Pinned version | Used for |
| --- | --- | --- |
| fastapi | 0.168.5 | API app, validation, static serving |
| uvicorn | 0.58.0 | ASGI server |
| pandas | 3.1.2 | Data cleaning, features, aggregation |
| numpy | 2.4.6 | Numerical operations |
| scikit-learn | 1.9.1 | K-Means, logistic regression, metrics, splits |
| lightgbm | 4.7.0 | Forecast, churn, CLV models; quantile bands |
| xgboost | 3.2.0 | Forecast, churn, CLV comparison models |
| joblib | 1.6.0 | Pipeline utility dependency |
| pydantic | 2.14.4 | Request schemas / validation |
| openpyxl | 3.1.5 | Excel reading for pipeline |
| python-calamine | 0.11.0 | Fast Excel parsing |
| pyarrow | 27.0.0 | Parquet read/write |

The assistant uses only the Python standard library (`urllib.request`, `json`) for HTTP — no SDK or
extra package.

### 3.3 Frontend packages (`frontend/package.json`)

- **Runtime:** React 18.3.1, React DOM 18.3.1, React Router DOM 6.30.0, Recharts 2.15.0,
  lucide-react 0.460.0.
- **Build/dev:** Vite 6.0.7, TypeScript ~5.6.3, `@vitejs/plugin-react` 4.3.4, React type packages.
- **Fonts:** Plus Jakarta Sans is bundled locally in `frontend/public/fonts/` and copied into
  `frontend/dist/fonts/` — no runtime font CDN.

### 3.4 Data and network prerequisites

- The app works out of the box from committed outputs: `data/processed/*` and `backend/artifacts/*`
  are tracked. `data/raw/` is git-ignored.
- `.\pipeline.ps1` downloads the raw UCI zip automatically if `data/raw/online_retail_II.xlsx` is
  missing (from `https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip`).
- No external network call happens during normal dashboard browsing. Only assistant chat (and AI
  status resolution) talks to the configured provider; pipeline download/install need network.

### 3.5 Optional AI configuration

The core dashboard and simulators work without any AI key. The Pulse AI assistant needs an API key
(or a local Ollama server) configured in the project-root `.env`; see §5 and [RUNBOOK.md](RUNBOOK.md).

---

## 4. Quick start

### 4.1 One-command launch (Windows)

```powershell
# from the project root
.\run.ps1
```

- `run.bat` (double-click) opens the app in a new window, waits for `/api/health`, then opens the
  browser. If the app is already healthy on port 8000, it just opens the browser.
- `run.ps1` creates `.venv` and installs Python dependencies if missing, runs `npm install` if
  `frontend/node_modules` is missing, builds the frontend only with `-Build` or if
  `frontend/dist/index.html` is missing, checks the port, then starts Uvicorn in the foreground.
- Options: `.\run.ps1 -Build` (force fresh UI build), `.\run.ps1 -Port 8080`.

URLs once running:

- Dashboard: <http://127.0.0.1:8000/>
- Swagger UI: <http://127.0.0.1:8000/docs>
- Health: <http://127.0.0.1:8000/api/health>

### 4.2 Development mode (hot reload)

```powershell
.\dev.ps1
```

Starts FastAPI with `--reload` on `http://127.0.0.1:8000` and Vite on `http://localhost:5173`
(which proxies `/api` to port 8000). Requires the `.venv` created by a prior `run.ps1` run. Port 8000
must be free.

### 4.3 Rebuild data and models

```powershell
.\pipeline.ps1              # step 01 cleaning/features/EDA + step 02 model training
.\pipeline.ps1 -Download    # force re-download UCI raw data first
```

Then **restart the backend** (or rerun `.\run.ps1`) — the API's in-memory artifact caches do not
notice changed files. Full pipeline runtime is several minutes, dominated by Excel parsing of ~1.07M
rows.

### 4.4 Smoke test

With the app running:

```powershell
.\.venv\Scripts\python.exe backend\smoke_test.py
# or: cd backend; ..\.venv\Scripts\python.exe smoke_test.py
# optional alternate base URL: python backend\smoke_test.py http://127.0.0.1:8080
```

### 4.5 Manual setup on macOS/Linux or a custom environment

```bash
python -m venv .venv
source .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
cd frontend && npm install && npm run build && cd ..
cd backend && python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

To retrain without PowerShell scripts, ensure `data/raw/online_retail_II.xlsx` exists (download and
extract the UCI zip into `data/raw/`), then run `python backend/pipeline/01_prepare_data.py` followed
by `python backend/pipeline/02_train_models.py` from the project root.

---

## 5. Configuration

### 5.1 AI assistant configuration (`.env`)

| Item | Behaviour |
| --- | --- |
| File location | `<project root>\.env` |
| Template | [`.env.example`](../.env.example) (committed, key blank) |
| Creation | On first status/chat request, `assistant.py` copies `.env.example` to `.env` if `.env` is missing |
| Commit policy | `.env` and `.env.local` are git-ignored; never commit them |
| Reload behaviour | `.env` is re-read on every assistant request — saving a new key needs no backend restart |
| Precedence | Process environment variables (`AI_*`) override values in `.env` |
| Keys read | `AI_PROVIDER`, `AI_API_KEY`, `AI_MODEL`, `AI_BASE_URL` |

`AI_PROVIDER=auto` (default) detects the provider from the key prefix; any other non-empty key
defaults to OpenAI-compatible. Set `AI_PROVIDER` explicitly for gateways or local models. Provider
aliases: `openai-compatible`/`openai_compatible` → `openai`, `google` → `gemini`, `claude` → `anthropic`.

| Provider | Auto-detect prefix | Default base URL | Default model | Notes |
| --- | --- | --- | --- | --- |
| `openai` | `sk-...` (default for unrecognised keys) | `https://api.openai.com/v1` | `gpt-4o-mini` | Also use for any OpenAI-compatible gateway with `AI_BASE_URL` / `AI_MODEL` |
| `anthropic` | `sk-ant-...` | `https://api.anthropic.com/v1` | `claude-sonnet-4-5` | Messages API, `x-api-key` |
| `gemini` | `AIza...` | `https://generativelanguage.googleapis.com/v1beta` | `gemini-2.5-flash` | `generateContent` |
| `openrouter` | `sk-or-...` | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` | Sends referer/title headers |
| `groq` | `gsk_...` | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` | OpenAI-compatible |
| `ollama` | must be set explicitly | `http://localhost:11434/v1` | `llama3.2` | No key required |

`AI_MODEL` and `AI_BASE_URL` override the defaults for any provider. `AI_BASE_URL` is commented in
`.env.example`; add an active `AI_BASE_URL=https://...` line if using a custom endpoint.

### 5.2 How the assistant resolves config

1. Read `.env` (creating it from `.env.example` if absent); process env takes precedence.
2. If `AI_PROVIDER=auto`, infer from key prefix (empty key → not configured).
3. Resolve base URL and model from defaults plus `AI_BASE_URL` / `AI_MODEL` overrides.
4. `GET /api/assistant/status` returns `configured`, `provider`, `provider_label`, `model`,
   `config_file`, `config_path`, `reason` — **never the key**.
5. `POST /api/assistant/chat` returns `{reply, provider, model}`. The frontend uses only `reply`.

The panel UI shows only a readiness status (`Grounded in your data`, `Not configured yet`,
`Connecting…`, or `Assistant service unreachable`) — no provider/model name or tooltip. Provider
names and HTTP diagnostics can still appear inside error messages returned by the provider adapter
(e.g. a 401 hint) and in raw API JSON for diagnostics.

### 5.3 Other settings and hidden constants

These are currently fixed in code, not user-configurable:

- Currency: GBP (£), matching the UCI dataset.
- Category taxonomy: 11 categories from keyword rules in `01_prepare_data.py`.
- Churn/CLV observation windows: cutoff 1 Dec 2010, outcome window 1 Dec 2010 – 1 Dec 2011.
- Forecast: 12-week holdout, 8-week future horizon, 80% P10–P90 band.
- Simulator defaults: margin 35%, horizon 4 weeks, pricing grid capped at −50% discount to +25%
  price increase; targeting defaults min churn 50%, lift 15%, offer discount 10%, contact cost £0.75.
- Frontend API base: same origin by default; override at build time with `VITE_API_BASE`.

Making currency, margin defaults, category handling and cutoffs configurable per dataset is part of
Phase 1.

---

## 6. Architecture

### 6.1 High-level view

```
┌────────────────────────────────────────────────────────────────────────────┐
│ Browser — React 18 + TypeScript + Vite + Recharts (frontend/src)            │
│  Layout (rail, top tabs, mobile drawer) + 6 pages + Pulse AI panel         │
│  api.ts (fetch hooks, abort handling) · styles.css (light glass theme)     │
└───────────────────────────────┬────────────────────────────────────────────┘
                                │  fetch /api/*  (JSON)
┌───────────────────────────────▼────────────────────────────────────────────┐
│ FastAPI — backend/app/main.py                                              │
│  read-only analytics endpoints · POST simulators · assistant proxy         │
│  serves built SPA from frontend/dist (static assets + history fallback)    │
└───────┬───────────────────────────────┬─────────────────────────┬──────────┘
        │ lru_cache                     │ pure functions          │ HTTPS
        ▼                               ▼                         ▼
 backend/artifacts/*.json, *.parquet   app/simulator.py       Configured AI provider
 data/processed/eda_summary.json       pricing + targeting     (via app/assistant.py,
        ▲                                                       stdlib urllib only)
        │ produced by
 backend/pipeline/01_prepare_data.py → 02_train_models.py
        ▲
 data/raw/online_retail_II.xlsx  →  data/processed/*.parquet + eda_summary.json
```

### 6.2 Components and responsibilities

| Component | Responsibility |
| --- | --- |
| `frontend/src/pages/*` | One component per page: `Overview`, `Forecast`, `Segments`, `ChurnClv`, `Simulator`, `Insights` |
| `frontend/src/components/Layout.tsx` | App shell, brand mark, sidebar rail, top pill tabs, topbar status pills, mobile drawer, page titles, `<Outlet/>`, `<Assistant/>` |
| `frontend/src/components/Assistant.tsx` | Floating launcher, chat panel, markdown-lite rendering, suggestion chips, setup card, readiness status, `PulseMark` SVG logo |
| `frontend/src/components/ui.tsx` | Shared presentational primitives (cards, chart wrappers, pills, empty/loading states) |
| `frontend/src/api.ts` | `apiGet`, `apiPost`, `useApi`, `usePost`, abort controllers, `ApiError` |
| `frontend/src/types.ts` | TypeScript contracts for every API response/request |
| `frontend/src/styles.css` | Entire light-glass design system, layout, responsive breakpoints, assistant styles |
| `backend/app/main.py` | FastAPI routes, Pydantic validation, artifact loading/caching, customer explorer filtering/sorting/paging, SPA serving |
| `backend/app/simulator.py` | Stateless pricing and campaign-targeting math (no I/O) |
| `backend/app/assistant.py` | `.env` resolution, provider adapters, context digest, prompt, message normalisation |
| `backend/pipeline/01_prepare_data.py` | Raw Excel → clean transactions, weekly aggregates, RFM/customer features, EDA summary |
| `backend/pipeline/02_train_models.py` | Forecast, K-Means segmentation, churn/CLV, elasticity; writes artifacts |
| `backend/smoke_test.py` | 24 stdlib API checks against a running server |
| `run.ps1` / `run.bat` / `dev.ps1` / `pipeline.ps1` | Windows launchers and pipeline runner |
| `data/processed/` | Tracked cleaned data + EDA summary consumed by the API |
| `backend/artifacts/` | Tracked trained-model outputs and customer scores served by the API |
| `frontend/dist/` | Tracked production build served by FastAPI |
| `.env` / `.env.example` | Local secret config (ignored) / committed template |
| `docs/` | Screenshots + this handbook set |

### 6.3 Request flows

- **Dashboard GET** (`/api/overview`, `/api/forecast`, `/api/segments`, `/api/churn-clv`,
  `/api/elasticity`, `/api/insights`): route → cached JSON/Parquet read → JSON response. The forecast
  route accepts `?series=` (case-insensitive, 404 for unknown series) and returns the artifact or a
  filtered single-series view.
- **Customer explorer:** `GET /api/customers/filters` derives segments/risk bands/countries from
  `customer_scores.parquet`; `GET /api/customers` filters in pandas then sorts/paginates;
  `GET /api/customers/{id}` returns the full record plus its segment metadata.
- **Simulators:** `POST /api/simulate/pricing` validates category names, loads `elasticity.json`,
  runs `run_pricing_simulation`. `POST /api/simulate/targeting` validates segments/bands, loads
  segments metadata and `customer_scores.parquet`, runs `run_targeting_simulation`. Both are pure
  calculations over the stored artifacts — they never mutate data.
- **Assistant:** `GET /api/assistant/status` resolves `.env` only. `POST /api/assistant/chat`
  normalises/truncates history, builds a system message containing instructions + current page +
  a digest of all artifacts, then calls the provider. It does not write to artifacts or invoke the
  simulator endpoints; replies are read-only guidance.
- **SPA:** if `frontend/dist` exists, `/assets` is mounted as static files and a catch-all route
  serves real files or falls back to `index.html`; unknown `/api/*` paths return 404. React Router
  redirects unknown client routes to `/`.

### 6.4 Caching and process model

- `load_json`, `load_parquet`, `load_scores`, `load_eda` in `main.py` are unbounded `lru_cache`s.
  Assistant-side `_artifact_json`, `_eda`, `_scores`, `_context_digest` are also cached in-process.
- **Consequence:** after rerunning the pipeline, restart the backend (or run with `--reload`) to
  serve new artifacts. Editing `.env` does *not* need a restart.
- Single Uvicorn process; no database, queue, session store or background worker. Chat history lives
  in the browser tab's `sessionStorage` (`rp-assistant-chat-v1`).

### 6.5 Repository map

```
Project_retailpulse/
├─ run.ps1 / run.bat / dev.ps1 / pipeline.ps1     Windows launchers + pipeline runner
├─ README.md                                       public readme, screenshots, detailed results
├─ .env.example                                    AI config template (no secrets)
├─ .env                                            local AI secret (git-ignored)
├─ .gitignore
├─ docs/
│  ├─ README.md                                    documentation index
│  ├─ PROJECT_HANDBOOK.md                          this file
│  ├─ STATUS.md                                    current state / roadmap / decisions
│  ├─ RUNBOOK.md                                   operations & troubleshooting
│  ├─ PHASE_1_SPEC.md                              approved bring-your-own-data specification
│  └─ screenshots/                                 01–09 README images
├─ backend/
│  ├─ requirements.txt
│  ├─ smoke_test.py                                24 API checks
│  ├─ app/
│  │  ├─ __init__.py
│  │  ├─ main.py                                   FastAPI app + routes + SPA serving
│  │  ├─ assistant.py                              Pulse AI config, digest, provider adapters
│  │  └─ simulator.py                              pricing + targeting math
│  ├─ pipeline/
│  │  ├─ 01_prepare_data.py                        clean, categorise, aggregate, RFM, EDA
│  │  └─ 02_train_models.py                        forecast, segments, churn/CLV, elasticity
│  └─ artifacts/                                   trained outputs (tracked)
├─ data/
│  ├─ raw/                                         UCI xlsx/zip (git-ignored, not committed)
│  └─ processed/                                   cleaned parquet + eda_summary.json (tracked)
├─ frontend/
│  ├─ package.json / package-lock.json / tsconfig.json / vite.config.ts / index.html
│  ├─ public/                                      favicon + bundled Plus Jakarta Sans fonts
│  ├─ src/                                         pages, components, api.ts, types.ts, styles.css
│  ├─ node_modules/                                local dependencies (git-ignored)
│  └─ dist/                                        production build (tracked)
├─ models/                                         reserved, empty
└─ reports/figures/                                reserved, empty
```

---

## 7. Data and pipeline

### 7.1 Source dataset

- **UCI Machine Learning Repository — Online Retail II**:
  <https://archive.ics.uci.edu/dataset/502/online+retail+ii>
- Transactions of a UK-based online gift retailer, **1 Dec 2009 – 9 Dec 2011**, two Excel sheets
  (1,067,371 raw rows). Currency: **GBP (£)**. Customer IDs are anonymised integers.
- Check the UCI dataset page for citation/licence terms before redistributing the raw file. The raw
  file is not committed; processed aggregates and customer-level model outputs are.

### 7.2 Step 01 — prepare data (`backend/pipeline/01_prepare_data.py`)

| Action | Rows |
| --- | ---: |
| Raw rows (both sheets) | 1,067,371 |
| Exact duplicates removed | −34,335 |
| Cancellations / returns removed (`InvoiceNo` starts with `C`, negative quantity) | −19,104 |
| Non-product lines removed (postage, fees, adjustments, missing price) | −4,790 |
| Remaining non-positive quantity removed | −3,362 |
| Remaining non-positive price removed | −2,566 |
| **Clean line items** | **1,003,214** |

Key facts:

- **Clean totals:** £19,642,692.15 revenue, 39,516 orders, 5,852 identified customers, 4,877
  products, 11,187,774 units, 43 countries, £497.08 average order value, 72.35% repeat-customer
  share, +3.0% YoY growth (Jan–Nov 2011 vs Jan–Nov 2010).
- **Anonymous sales:** 226,637 clean rows have no customer ID (13.1% of revenue). Kept in
  revenue/product/country KPIs, excluded from customer-level modelling.
- **Categories:** heuristic keyword rules on product descriptions (no category column exists in the
  raw data). First matching rule wins. 11 categories including an `Other` bucket (~8% of revenue):
  `Bags & Luggage`, `Bath & Beauty`, `Christmas`, `Garden & Outdoor`, `Home Decor`,
  `Jewellery & Accessories`, `Kitchen & Dining`, `Lights & Candles`, `Other`, `Stationery & Party`,
  `Toys & Games`.
- **Churn/CLV windows:** features from 1 Dec 2009 – 30 Nov 2010; outcomes in the following 12
  months (1 Dec 2010 – 30 Nov 2011); customers need at least one pre-cutoff order → 4,239 modelling
  customers.
- **Outputs:** `transactions.parquet` (1,003,214 rows × 10 columns), `weekly_category.parquet`
  (1,122 rows = 102 weeks × 11 categories; columns week_start, category, units, revenue, orders),
  `customer_features.parquet` (5,852 × 16), `customer_modeling.parquet` (4,239 × 18),
  `eda_summary.json`.

### 7.3 Step 02 — train models (`backend/pipeline/02_train_models.py`)

Reads `data/processed/`, writes to `backend/artifacts/`: forecast models/bands/drivers, K-Means
segments, churn/CLV comparisons/calibration/risk bands/priority targets, elasticity estimates, and
per-customer scores. Runs in five printed stages: forecast, segmentation, churn + CLV, elasticity,
finalize. Random seed 42 for clustering/splits; forecast uses a strict temporal holdout.

### 7.4 Processed data files (`data/processed/`)

| File | Contents |
| --- | --- |
| `transactions.parquet` | Clean line items: invoice, stock_code, description, quantity, invoice_date, price, customer_id, country, revenue, category |
| `weekly_category.parquet` | Week × category units, revenue and order counts |
| `customer_features.parquet` | Full-period RFM + behaviour features per customer as of 10 Dec 2011 |
| `customer_modeling.parquet` | Cutoff features, churn label, future 12-month orders/spend for 4,239 customers |
| `eda_summary.json` | KPIs, quality counters, monthly/weekly revenue, category/country/weekday/hour summaries, top products |

### 7.5 Artifacts served by the API (`backend/artifacts/`)

| File | Consumed by |
| --- | --- |
| `forecast.json` | `/api/forecast`, `/api/insights`, assistant digest |
| `segments.json` | `/api/segments`, customer detail segment metadata, targeting colors, `/api/insights` |
| `churn_clv.json` | `/api/churn-clv`, `/api/insights`, assistant digest |
| `elasticity.json` | `/api/elasticity`, `/api/simulate/pricing`, `/api/insights` |
| `customer_scores.parquet` | `/api/health` row count, `/api/simulate/targeting`, customer explorer, assistant digest (5,852 customers × 28 columns) |

`GET /api/health` checks presence of the five required scored artifacts; `status: "ok"` does not
recompute anything.

---

## 8. Analytics methods and results (as shipped)

All numbers below describe the bundled UCI dataset and the artifacts generated at the baseline. They
should not be generalised to another retailer without retraining. Full comparison tables and
category-level numbers are in the [root README](../README.md#4-methods-validation--results).

### 8.1 Demand forecast

- **Task:** weekly revenue for 12 series (Total + 11 categories), direct multi-horizon gradient
  boosting pooled across series with `category_code` as a feature.
- **Features:** lags 1–4/8/52 weeks, seasonal-naive anchor (same week last year), rolling
  means/std/min/max, horizon, calendar/seasonality terms, days to Christmas, holiday flag.
- **Validation:** strict temporal holdout — the evaluation model never sees the final 12 weeks
  (12 Sep – 28 Nov 2011, origin 5 Sep 2011) as targets or origins; delivered future model is refit on
  all history. Quantile models produce P10/P90 (80% band), clipped at zero.
- **Total holdout result:** **XGBoost selected, WMAPE 12.07%** (MAE £34,543, RMSE £46,093), ahead of
  LightGBM 12.13%, seasonal naive 14.78%, last week 34.59%, 4-week moving average 41.66%.
- **8-week outlook (5 Dec 2011 – 23 Jan 2012):** £1,200,004 point forecast; 80% band £794,885 –
  £1,749,937 (width £955,052).
- **Caveats:** the near-closed post-Christmas week of 26 Dec has a tiny point forecast (£7,187) and a
  very wide band (£0 – £124,200) — shown as absolute band width, not a misleading percentage.
  Category WMAPE ranges from ~12% (Total) to ~106% (Bath & Beauty — small, sparse, noisy); per-series
  accuracy is shown in the UI.

### 8.2 Customer segmentation

- K-Means on standardised recency (days), `log1p(frequency)` and `log1p(monetary)`, snapshot
  10 Dec 2011, 5,852 customers. Chosen `k = 5` (largest k within 0.05 silhouette of best;
  silhouette 0.365 vs best k=3 at 0.401, chosen for actionable granularity). RFM quintile scores
  (1–5) profile each segment.

| Segment | Customers | Share | Historic revenue | Revenue share | Avg spend | Recommended action |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Champions | 890 | 15.2% | £11.91M | 69.8% | £13,378 | Reward & retain — loyalty perks, early access, VIP support |
| Loyal Customers | 1,689 | 28.9% | £3.27M | 19.2% | £1,936 | Upsell & cross-sell — bundles and loyalty tiers |
| At Risk | 847 | 14.5% | £1.07M | 6.3% | £1,260 | Win-back — personalised reactivation offer |
| Occasional / Regulars | 1,348 | 23.0% | £556.5k | 3.3% | £413 | Grow — category recommendations, targeted promotions |
| Hibernating | 1,078 | 18.4% | £268.2k | 1.6% | £249 | Low-cost reactivation — broad discounts only if profitable |

### 8.3 Churn risk and CLV

- **Modelling set:** 4,239 customers (3,391 train / 848 stratified test; test churn rate 36.1%),
  18 features covering recency, frequency, monetary, units, AOV, product breadth, tenure, order
  cadence, basket size, active months, recent 90-day activity, UK flag, monthly rates and ratios.
  Churn label = no purchase in the 12 months after cutoff.

| Churn model | ROC-AUC | PR-AUC | Brier | Recall @ top 20% |
| --- | ---: | ---: | ---: | ---: |
| **Logistic Regression (selected)** | **0.7885** | **0.6508** | **0.1770** | **68.8%** |
| LightGBM | 0.7836 | 0.6262 | 0.1804 | 65.9% |
| XGBoost | 0.7834 | 0.6231 | 0.1802 | 65.3% |

Calibration (predicted → actual): 4.5% → 2.9%, 18.2% → 19.3%, 35.6% → 38.2%, 51.2% → 50.9%,
68.0% → 68.8%.

| CLV model (holdout, 848 customers) | MAE | RMSE | R² |
| --- | ---: | ---: | ---: |
| **Two-part ratio LightGBM (selected)** | **£1,077.14** | **£5,272.90** | **0.768** |
| Two-part ratio XGBoost | £1,117.85 | £5,660.75 | 0.733 |
| Historic spend × P(active) | £1,165.14 | £5,368.52 | 0.760 |
| Historic spend baseline | £1,271.52 | £5,395.86 | 0.757 |
| Zero-spend baseline | £1,885.58 | £11,108.92 | −0.030 |

- **CLV definition:** predicted spend in the next 12 months:
  `CLV = P(active) × historic spend × predicted spend-growth ratio`; ratio regressor trained only on
  customers who stayed active.
- **Portfolio:** total predicted 12-month CLV **£9.93M**, average **£1,696** across 5,852 scored
  customers.
- **Risk bands (all scored customers):**

| Band | Rule | Customers | Historic revenue | Avg churn prob | Avg predicted CLV |
| --- | --- | ---: | ---: | ---: | ---: |
| Low | churn < 25% | 2,581 | £14.83M | 8% | £3,526 |
| Medium | 25%–50% | 1,280 | £1.19M | 38% | £427 |
| High | 50%–75% | 1,044 | £550.6k | 59% | £206 |
| Critical | ≥ 75% | 947 | £498.7k | 86% | £68 |

- The dashboard lists the 10 priority win-back targets (high predicted CLV among at-risk customers;
  e.g. #16754 — Champion, 67% churn risk, £8,995 predicted CLV, £65,500 historic spend).
- **Customer explorer:** filter by segment, risk band, country, min/max churn, min CLV; search by
  customer ID or country; sort by churn/CLV/monetary/recency/frequency/AOV; paginate; open a full
  profile drawer. The drawer flags the tension when a historically high-value segment member has
  high predicted churn.

### 8.4 Price elasticity

- **Method:** within-item fixed-effects log-log regression on the weekly item panel
  (`log(units) ~ log(price)` after removing item means), so stable product differences cannot bias
  the estimate. Estimates are **associational**, not from price experiments.
- **Overall:** **ε = −1.934** (SE 0.008, t = −244.9) across 3,269 items and 178,089 item-weeks.
- **By category** (all `high` confidence, |ε| > 1, t < −3): Christmas −2.420, Toys & Games −2.303,
  Bath & Beauty −2.265, Stationery & Party −2.093, Garden & Outdoor −2.058, Lights & Candles −2.056,
  Bags & Luggage −1.920, Home Decor −1.877, Other −1.873, Kitchen & Dining −1.769,
  Jewellery & Accessories −1.547.
- **Simulator assumption:** constant elasticity per category, clipped to [−4, −0.5], no
  cross-category, competitor or seasonality-interaction effects.

### 8.5 Pricing & Promo simulator

For category price move `d%` (positive = discount, negative = price increase, range −25% to +50%),
`m = 1 − d/100`, units multiplier `m^ε`, and over `weeks`:

```
revenue = base_weekly_revenue × weeks × m × m^ε
profit  = revenue − (base_weekly_revenue × weeks × (1 − margin)) × m^ε
```

- Controls: margin on base price (1–95%, default 35%), horizon (1–52 weeks, default 4), per-category
  sliders in 1% steps, presets (No change / 10% off all / 20% off all), **Apply optimizer prices**.
- Optimizer: independently searches price change from −50% (discount) to +25% (increase) per
  category to maximise profit. At the default 35% margin it mostly raises prices (many at the +25%
  cap; Christmas +11%, Toys & Games +15%, Bath & Beauty +16%, Stationery & Party +24%) for
  **+10.69% profit** (£469.9k → £520.2k) on **−17.44% revenue**.
- Why revenue and profit move in opposite directions: |ε| > 1 means discounts lift units/revenue but
  usually cut profit at normal margins. At high margins (e.g. 60%) the uniform discount sweep can
  have an interior peak and the UI caption explains it. Extrapolation beyond the caps is not credible,
  which is why they exist.

### 8.6 Campaign Targeting simulator

> **Transparent what-if calculator, not an estimated uplift model.** The dataset has no
> campaign/control data, so retention lift is an explicit user assumption.

- Eligibility: optional segment chips, risk-band chips, minimum churn probability slider, optional cap
  on customers to contact (ranked by predicted CLV). Customers with churn probability ≥ 100% are
  excluded.
- Math (in `simulator.py`):
  - `incremental revenue = retention lift × Σ predicted CLV of targeted customers`
    (CLV is already probability-weighted by churn).
  - `net incremental profit = incremental revenue × (margin − offer discount) − targeted customers × contact cost`.
  - `ROI = net incremental profit ÷ (discount cost + contact cost)`.
- Default result (all segments, min churn 50%, no cap, 15% lift, 10% discount, £0.75 contact cost,
  35% margin): **1,989 targeted, £41.8k incremental revenue, £8.97k net incremental profit,
  158% ROI**.
- Sensitivity: net profit and ROI shown for retention lift 5%–40% with current setting marked.
- Targeted vs blast: capping at 500 customers keeps **63%** of incremental profit while contacting
  **25%** of the audience (ROI 158% → 203%).
- By-segment table: At Risk, Occasional / Regulars, Hibernating, Champions, Loyal Customers.

### 8.7 Model Insights

`GET /api/insights` aggregates forecast, segmentation, churn, CLV, elasticity and data-quality
metadata (best model, holdout comparisons, feature importance, silhouette-by-k, risk bands,
calibration, limitations) so the Insights page can document methods and responsible-use notes.

---

## 9. API reference

Base URL: `http://127.0.0.1:8000`. All responses are JSON. Validation errors are 400 (domain checks)
or 422 (Pydantic schema); unknown customer/series is 404; assistant failures map to 400/502/503/504.

| Method | Endpoint | Purpose / notes |
| --- | --- | --- |
| GET | `/api/health` | `{status, artifacts: {name: bool}, rows: {scored_customers}}` |
| GET | `/api/overview` | KPIs, quality counters, monthly/weekly revenue, categories, countries, top products, weekday/hour patterns |
| GET | `/api/forecast?series=Total` | Full forecast artifact, or one series filtered case-insensitively (404 if unknown) |
| GET | `/api/segments` | Segmentation metadata, segment profiles, scatter `points` |
| GET | `/api/churn-clv` | Churn/CLV comparisons, calibration, risk bands, top risk/CLV lists, priority win-back targets |
| GET | `/api/customers/filters` | Available segments, risk bands, country counts, total |
| GET | `/api/customers` | Paginated explorer. Query: `segment`, `risk_band`, `country`, `min_churn`, `max_churn`, `min_clv`, `search`, `sort` (`churn_prob` default, `clv_pred`, `monetary`, `recency_days`, `frequency`, `avg_order_value`), `order` (`asc`/`desc`), `limit` (1–200, default 25), `offset` |
| GET | `/api/customers/{id}` | Full customer profile + `segment_meta`; 404 if unknown |
| GET | `/api/elasticity` | Overall + per-category elasticity, base weekly revenue map, simulator note |
| POST | `/api/simulate/pricing` | Request: `{discounts: {category: pct}, margin_pct, horizon_weeks}`. Returns totals, per-category economics, uniform 0–50% discount curve, optimizer recommendation. Unknown category → 400 |
| POST | `/api/simulate/targeting` | Request: `{segments?, risk_bands?, min_churn?, max_customers?, retention_lift_pct?, offer_discount_pct?, contact_cost?, margin_pct?}`. Returns eligible/targeted/all economics, per-segment breakdown, sensitivity. Unknown segment/band → 400 |
| GET | `/api/insights` | Aggregated model methods/metrics/limitations |
| GET | `/api/assistant/status` | AI readiness diagnostics: `configured`, `provider`, `provider_label`, `model`, `config_file`, `config_path`, `reason` — never the key |
| POST | `/api/assistant/chat` | Request: `{messages: [{role: "user" or "assistant", content}], page?}` (1–40 messages, max 8,000 chars each). Returns `{reply, provider, model}`; UI renders `reply` only |
| GET | `/docs` | FastAPI Swagger UI (plus `/openapi.json`) |

Request constraints worth knowing:

- `PricingRequest`: `discounts` map of category → percent where positive 0–50 is a discount and
  negative −25–0 is a price increase (backend clamps values to [−25, 50]); `margin_pct` 1–95
  (default 35); `horizon_weeks` 1–52 (default 4).
- `TargetingRequest`: `min_churn` 0–1 (default 0.5); `max_customers` 1–20,000 or null;
  `retention_lift_pct` 0–100 (default 15); `offer_discount_pct` 0–80 (default 10); `contact_cost`
  0–100 GBP (default 0.75); `margin_pct` 1–95 (default 35).
- Assistant: backend normalises history to the last 16 messages, 4,000 chars per message and 16,000
  chars total; last message must be from `user`; upstream timeout is 75 s.
- In `local` mode CORS is `allow_origins=["*"]` with `allow_credentials=False`, and there is no
  authentication or rate limiting. Hosted modes (`supabase`/`required`) use the `RP_ALLOWED_ORIGINS`
  allow-list (empty = same-origin only), Supabase Auth access tokens (`sb-access-token` cookie or
  `Authorization: Bearer …`) + refresh tokens (`sb-refresh-token` cookie; `POST /api/auth/refresh`,
  silent refresh in `/api/auth/me`, single 401 retry in the frontend) on private routes, and reject
  unsafe cookie-authenticated requests whose `Origin` header is cross-origin (`403`; absent `Origin`
  allowed for scripts/tests). Every response carries CSP + security headers and `/api/` responses are
  `Cache-Control: no-store`. `GET /api/healthz` is liveness; `GET /api/readyz` checks auth config,
  DB, storage and durable dispatch. Rate limiting is still deferred to M7.
- Unknown `/api/*` paths return 404; non-API paths fall back to the SPA/index.

`backend/smoke_test.py` covers 24 checks across the core analytics/simulator endpoints (including
invalid inputs and 404s). It does **not** call the two assistant endpoints; those are verified via a
mock provider and manual/live chat QA.

---

## 10. Frontend guide

### 10.1 Stack, scripts and build

| Command | Result |
| --- | --- |
| `cd frontend; npm install` | Install dependencies |
| `cd frontend; npm run dev` | Vite dev server on 5173, proxies `/api` to `127.0.0.1:8000` |
| `cd frontend; npm run build` | `tsc -b && vite build` → `frontend/dist/` (type errors fail the build) |
| `cd frontend; npm run preview` | Vite preview of the build |

`VITE_API_BASE` (optional compile-time env) prefixes fetch URLs in `api.ts`; empty means same origin.
Build output at baseline: `dist/index.html`, `dist/assets/index-*.js` (~758 KB), `dist/assets/index-*.css`
(~57 KB), fonts, favicon. Vite's chunk warning limit is raised to 1200 KB.

### 10.2 Routes and pages

| Route | Page component | Notes |
| --- | --- | --- |
| `/` | `pages/Overview.tsx` | 6 KPI cards, insight strip, monthly/weekly charts, category donut, country bars, buying-pattern charts, top products |
| `/forecast` | `pages/Forecast.tsx` | Series selector (Total + categories), history/backtest/forecast chart with band, model comparison, drivers, per-category accuracy table |
| `/segments` | `pages/Segments.tsx` | Segment cards with RFM profile/action, mix donut, revenue concentration, scatter |
| `/churn-clv` | `pages/ChurnClv.tsx` | Model comparison, calibration, segment CLV, risk bands, priority win-back targets, filterable/sortable/paginated customer explorer and profile drawer |
| `/simulator` | `pages/Simulator.tsx` | Tabs: Pricing & Promo and Campaign Targeting, with charts, presets, optimizer, comparisons, sensitivity |
| `/insights` | `pages/Insights.tsx` | Methodology, holdout comparisons, feature importance, silhouette by k, elasticity chart, quality counters, limitations |
| `*` | redirect to `/` | React Router fallback |

### 10.3 Layout, design and branding

- **Theme:** light glass design with soft gradients, rounded cards/pills, subtle borders and shadows;
  all styles live in `frontend/src/styles.css` (single stylesheet, ~76 KB).
- **Shell (`Layout.tsx`):** desktop sidebar rail with nav icons/labels and dataset metadata; topbar
  with pill tabs, date range pill, "Models trained · snapshot current" pill, and a Model notes button;
  page heading with title/subtitle; responsive mobile drawer with backdrop and menu button.
- **Responsive:** desktop multi-column grids, tablet 2-column grids, phone 2-column KPIs and slide-in
  navigation. Browser QA covers 1440×1000, 1280×720, 1024×900, 768×1000 and 390×844.
- **Pulse AI assistant (`Assistant.tsx`):** floating bottom-right launcher; navy tile/roundel with a
  continuous cyan → blue → indigo ribbon `P` monogram (`PulseMark`, inline SVG with a unique gradient
  id from `useId()`). The same mark appears in the panel header (rounded-square navy tile), empty
  state and assistant avatars. The launcher shows an `X` when open. There is no pulsing amber dot and
  no sparkle icon in the assistant.
- **Assistant header:** shows a status dot + `Grounded in your data` when configured, `Not configured
  yet` before a key is saved, `Connecting…` while checking, or `Assistant service unreachable` on
  error. It never displays provider or model names (and has no model tooltip). An empty chat shows
  starter prompt chips; setup card appears when no key is configured.
- **Chat rendering:** lightweight markdown (bold, headings, bullets/numbered lists, inline code),
  typing indicator, error bubble with retry, Escape to close, focus handling, history in
  `sessionStorage` under `rp-assistant-chat-v1` for the browser tab session.
- **Fonts:** Plus Jakarta Sans bundled in `frontend/public/fonts/` and referenced by `fonts.css`; no
  external font calls.
- **Other icons:** lucide-react (Layout nav, topbar Model notes link still uses `Sparkles`, page UI).

### 10.4 Data layer and state

- `api.ts` exposes `apiGet`, `apiPost`, `useApi<T>(path | null)` and `usePost<TReq,TRes>(path)`.
- `useApi` aborts stale fetches via `AbortController`, tracks `loading`/`error`, exposes `reload()`.
- `usePost` aborts the previous request and exposes `run(body)`, `data`, `loading`, `error`.
- No Redux/Zustand/React Query; local component state plus hook data. All API shapes are typed in
  `types.ts`; shared formatting helpers are in `format.ts`.

### 10.5 Change checklist for the frontend

1. Edit `frontend/src/**`.
2. Run `cd frontend; npm run build` and fix any TypeScript errors.
3. Restart/reload the backend or use `dev.ps1`; hard-refresh the browser.
4. Browser-check affected pages at desktop and mobile widths, check console for errors.
5. Commit source + rebuilt `frontend/dist/*` together. Retake screenshots in `docs/screenshots/` if
   visible UI changed, and update README/docs descriptions.

To add a page: add the component under `src/pages/`, register it in `src/App.tsx`, add an entry to
`NAV` and `TITLES` in `Layout.tsx`, add an API helper/type if needed, add a route to the FastAPI
catch-all awareness (SPA fallback already handles it), update smoke/docs if backend changes.

---

## 11. Testing and QA

### 11.1 What exists

| Check | How | Coverage |
| --- | --- | --- |
| Production frontend build | `cd frontend; npm run build` | TypeScript type-check + Vite bundle |
| API smoke test | `.\.venv\Scripts\python.exe backend\smoke_test.py` against a running backend | 24 checks: 11 GET endpoints plus series filter, bad sort 400, unknown customer 404; pricing (11 categories, discounts hurt profit at 35%, optimizer uplift > 0, negative discount = price increase, unknown category 400); targeting (segments/risk bands/cap, unknown segment 400) |
| Browser QA (manual/scripted headless Chromium) | Run app; inspect at 1440×1000, 1280×720, 1024×900, 768×1000, 390×844 | Zero console errors, no horizontal page overflow, no clipped tables, interactions, assistant panel, mobile drawer |
| Assistant backend checks | Mock provider endpoint + manual/live test | OpenAI-compatible, Anthropic/Gemini adapters; grounded system prompt + current page; multi-turn history; 401/connection failures; retry; 400 validation; 503 no key; live gateway reply |

**Not present yet:** automated frontend tests, pipeline unit tests, CI workflow, container build.
The smoke test does not cover assistant endpoints.

### 11.2 Manual QA checklist after a change

- Build passes with no TypeScript errors.
- `GET /api/health` returns `status: "ok"` with all five artifacts true.
- Smoke test reports 24/24 PASS (or updated count).
- Every page loads at desktop and phone width with no console errors or horizontal scrolling.
- Interactions for the changed area:
  - Forecast: switch series, inspect band table/caveat.
  - Simulator: pricing presets, sliders, margin/horizon, optimizer; targeting chips, churn slider,
    customer cap, targeted-vs-blast comparison, sensitivity.
  - Churn & CLV: explorer search, filters, sort, pagination, drawer open/Escape.
  - Assistant: launcher opens/closes, setup vs ready state, suggestion chips, send message, markdown,
    error/retry, history persists across navigation, no provider/model visible in panel header.
- Changed UI screenshots refreshed in `docs/screenshots/` (9 files as listed in README).

### 11.3 QA issues already fixed (context for regressions)

- Pricing simulator clamped negative discounts (price increases) to 0, breaking optimizer apply —
  fixed clamp range, sweep range and added a smoke check.
- Elasticity chart axis/bars reversed → rebuilt on absolute elasticity (0–2.6 axis, true ε tooltip).
- Insights segment table clipped → compact merged table.
- Targeting outcome/sensitivity tables clipped in a 2-column grid → stacked full width with a cost
  breakdown strip.
- Forecast band-width % was absurd for the near-closed 26 Dec week → absolute P90−P10 range + caveat.
- Explorer controls wrapped awkwardly and KPI cards left orphans at mid widths → tuned breakpoints.
- Drawer recommended action could contradict high churn for a Champion/Loyal customer → added
  "read both signals together" note.
- Hard-coded "11 categories" KPI → now derived from data.

### 11.4 Verification snapshot and policy

Dated verification results live in [STATUS.md](STATUS.md). Re-run at least the build, health check
and smoke test before every push; re-run browser QA when frontend or API responses change; re-run the
assistant mock/live checks when `assistant.py`, `.env` handling or the assistant UI changes.

---

## 12. Security, privacy and responsible use

- **Two auth modes.** `RP_AUTH_MODE=local` (default) has **no authentication or authorization**:
  every request is the synthetic `local-owner`, `/docs` is open, CORS is `*`, and assistant status
  exposes local `config_path` / provider / model diagnostics. Keep local mode on loopback/VPN only.
  `RP_AUTH_MODE=supabase` (or `required`) enforces Supabase Auth on every private route and checks
  roles (`viewer < editor < admin < owner`) server-side; `/docs`, `/redoc`, `/openapi.json` return
  404, assistant status returns only `configured` + `reason`, CORS uses the `RP_ALLOWED_ORIGINS`
  allow-list, and setting `Secure` cookies requires HTTPS (unless `RP_INSECURE_COOKIES=1` for local
  HTTP tests). Unsafe cookie-authenticated requests with a cross-origin `Origin` are rejected `403`.
  Every API response carries CSP, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`,
  `Permissions-Policy` and `Cross-Origin-Opener-Policy` (`no-store` on `/api/`); `vercel.json` mirrors
  headers for static assets. In `RP_STORAGE_MODE=supabase` workspaces/staging are mirrored to
  Supabase Storage; in `RP_JOB_MODE=github` jobs live in Postgres and run in the GitHub Actions worker
  with cancel/retry/stale recovery (worker callback is guarded by `X-RP-Worker-Token` /
  `RP_WORKER_SECRET`). Hosted mode has been verified against mocked/fake Supabase only - not a live
  project; TLS termination/HSTS at the proxy and rate limiting remain deployment/M7 work.
- **Secrets:** the AI key is read from `.env` (git-ignored) or process env; never returned in API
  responses. Do not log `.env`, paste keys into chat/issues, or commit `.env`. `.env.example` is the
  only tracked template. `SUPABASE_SERVICE_ROLE_KEY` is server-side only and must never be exposed
  in `VITE_*` variables or committed.
- **AI data flow:** assistant requests send the system prompt (which includes a compact digest of
  dataset KPIs, segments, model metrics, etc.), the current page name and the chat messages to the
  configured third-party provider. Do not type confidential or personal data into the chat. Replies
  are model-generated and can be wrong; check the source page and treat them as decision support.
  Chat history is stored in the browser tab's `sessionStorage` only.
- **Dataset privacy:** the bundled data is public, historical and anonymised integer customer IDs;
  no names, emails or addresses are used.
- **Responsible-use limits:** see §12.1 below. When uploading data in Phase 1, strip PII before
  upload (only order/product/customer-ID fields are needed) and keep workspace data local; see the
  Phase 1 spec for privacy requirements.

### 12.1 Model and product limitations

- **Single retailer / fixed dataset:** numbers describe the UCI gift retailer; categories are
  heuristic keyword buckets; results do not generalise to other retailers without retraining.
- **No campaign/control data:** the targeting simulator is assumption-driven; validate lift with
  A/B tests before spending. It is not a fitted causal uplift model.
- **Elasticity is associational and constant:** within-item fixed effects remove stable product
  differences, but price variation is not randomised; no competitor, cross-category or
  seasonality-interaction effects; extrapolation beyond +25% price increase / −50% discount is not
  credible.
- **Churn/CLV are 12-month-ahead estimates** from history up to the snapshot; a Champion can still
  have high predicted churn, which is why both signals are shown. CLV is spend-based (revenue, not
  margin); margin is a single user input, not product-level costs.
- **AI assistant** can misread or omit context, is read-only (does not run simulators or modify
  artifacts), depends on an external provider/key, and is unavailable offline unless using a local
  Ollama model.
- **Operational limits:** in default local mode workspace state and uploaded files persist on local
  disk under `data/workspaces/`; with `RP_STORAGE_MODE=supabase` they mirror to Supabase Storage and
  hydrate lazily into that local cache. In-process caches require restart after retraining. Default
  `RP_JOB_MODE=local` pipeline jobs run as subprocesses; `RP_JOB_MODE=github` moves the queue to
  Postgres + GitHub Actions `workflow_dispatch`, executing `backend/worker/run_remote_job.py` with
  cancellation polling, version publish/prune and failure preservation of the previous ready version.
  GitHub Actions CI exists (build + 154 tests + smoke), but there are no container images/Docker
  Compose stack, live Supabase/Vercel deployment or automated frontend tests yet. Hosted auth/RBAC
  and durability have been exercised against mocked/fake Supabase only, not a live Supabase project,
  Vercel deployment or real GitHub Actions worker run.

---

## 13. Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| **1 - Bring your own data** | Workspace/dataset switcher, CSV/Excel upload with column mapper, validation, parameterised pipeline and background jobs, per-workspace isolation, adaptive handling (categories, currency, margins, cutoffs), exports (CSV + PDF summary), 3 synthetic sample datasets, assistant grounded in active workspace | **Shipped** (`0d6e7d5`, polished `b53af2d`) - [PHASE_1_SPEC.md](PHASE_1_SPEC.md) |
| **2 - Accounts & collaboration** | Sign-up/login, workspaces per client/team, roles, shareable read-only links, white-label reports, scheduled connectors (Shopify/WooCommerce/Amazon/Stripe/S3), workspace-level AI credits/keys, streaming replies | **In progress - M1-M3 shipped** (`fa3eda7`, `0737549`, M3): schema/RLS, storage adapter, Vercel config, ML workflow, Supabase Auth proxy + recovery/refresh, organisations/RBAC, Supabase Storage mirror, durable Postgres + GitHub Actions worker with cancel/retry/recovery, health probes, CSP/headers, Origin checks; Docker assets not built; M4-M7 (share links, connectors, AI config/streaming, hardening) pending - [PHASE_2_SPEC.md](PHASE_2_SPEC.md) |
| **3 — Network, integrations & scale** | Opt-in anonymised benchmarks with k-anonymity thresholds, marketing/inventory integrations (Mailchimp/Klaviyo/Meta ads, restock tools), public API/webhooks, forecasting model monitoring/drift/retrain schedules, production storage/queue/observability | Not started |

Phase 1 success statement: a non-technical user can upload an order export (or try a sample
dataset), map columns, watch the pipeline run, and use the existing six pages, simulators, customer
explorer, exports and Pulse AI on their own data — while the UCI demo remains the default and
unchanged. See the specification for scope, data contract, API/UI design, milestones and acceptance
criteria.

---

## 14. Maintenance recipes

| Task | Do this |
| --- | --- |
| Change UI copy/style | Edit `frontend/src/**`, `npm run build`, verify at desktop + mobile, commit source + `dist`, refresh screenshots/docs if visible |
| Change backend data logic without retraining | Edit `backend/app/**`, restart backend, run smoke + browser checks; add smoke checks for new endpoints/validations |
| Retrain or change models | Edit `backend/pipeline/**`, run `.\pipeline.ps1`, restart backend, re-check metrics and UI values, update README results tables + affected screenshots + STATUS |
| Change assistant behaviour/prompt | Edit `SYSTEM_PROMPT` / digest / adapters in `backend/app/assistant.py`; re-run mock tests and a live chat check; keep provider/model name out of the panel UI |
| Rotate or set AI key | Edit `.env` (or process env); no restart needed; verify status; never commit `.env` — see [RUNBOOK.md](RUNBOOK.md) |
| Add a Python dependency | Add exact pin to `backend/requirements.txt`, install in `.venv`, retest; update handbook §3.2 |
| Add a frontend dependency | `cd frontend; npm install <pkg>`, rebuild, commit `package.json` + lockfile + `dist`; update handbook §3.3 |
| Add/modify API endpoint | Update `main.py`, `frontend/src/api.ts`/`types.ts` if consumed, `smoke_test.py`, handbook §9/README API table |
| Update docs after a change | [STATUS.md](STATUS.md) always; handbook for architecture/requirements/API/model changes; runbook for operational changes; README/screenshots for user-visible changes |
| Release/push | Run build + smoke + browser checks; commit (never `.env`, never user data); push `origin main`; verify remote SHA via GitHub API or `git ls-remote` |

Git basics:

```powershell
git status --short
git add <files>                 # or git add -A after checking .env is not staged
git commit -m "Concise summary"
git push origin main
# verify:
git rev-parse HEAD
git ls-remote origin refs/heads/main
```

---

## 15. Glossary

| Term | Meaning |
| --- | --- |
| **AOV** | Average order value = revenue ÷ orders |
| **CLV** | Customer lifetime value; here predicted spend over the next 12 months |
| **Churn (here)** | No purchase in the 12 months after the modelling cutoff |
| **Elasticity (ε)** | % change in units for a 1% change in price; absolute ε > 1 is elastic |
| **Holdout** | Data withheld from model fitting to measure out-of-sample error |
| **MAPE / WMAPE** | Mean absolute percentage error / weighted by actual revenue |
| **P10 / P90** | 10th/90th percentile forecast bounds → 80% prediction interval |
| **PR-AUC / ROC-AUC** | Precision-recall / ROC area under curve for ranking quality |
| **RFM** | Recency, Frequency, Monetary value |
| **ROI (targeting)** | Net incremental profit ÷ (discount cost + contact cost) |
| **Silhouette** | Cluster cohesion/separation score used to choose k |
| **Snapshot date** | Date at which customer features are measured (10 Dec 2011) |
| **SPA** | Single-page application (React app served from `frontend/dist`) |
| **Workspace (Phase 1)** | An isolated dataset + config + artifacts + jobs, owned by one user/client |

---

## 16. Handover checklist

- [ ] Clone the repo and open this handbook + [STATUS.md](STATUS.md).
- [ ] Install Python 3.11+ and Node 20+; run `.\run.ps1` and open <http://127.0.0.1:8000/>.
- [ ] Run `backend\smoke_test.py` and confirm all checks pass; open `/docs` to inspect the API.
- [ ] Optionally configure `.env` (copy `.env.example`; never commit it) and test the assistant.
- [ ] Read [RUNBOOK.md](RUNBOOK.md) for rebuild, troubleshooting and deployment.
- [ ] Read [PHASE_1_SPEC.md](PHASE_1_SPEC.md) and confirm the open decisions before starting the next phase.
- [ ] Check the remote is up to date with `git log --oneline -5` / `git ls-remote origin refs/heads/main`.
