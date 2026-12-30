# RetailPulse — Retail Analytics & Decision Simulator

A full-stack retail analytics project for the **UCI Online Retail II** dataset: demand forecasting,
customer segmentation, churn risk and customer lifetime value (CLV) scoring, price-elasticity
estimation, and two interactive decision simulators — all served from one FastAPI backend and a
React (Vite + TypeScript + Recharts) dashboard.

![Overview dashboard](docs/screenshots/01-overview.png)

> **Project documentation:** start with [docs/README.md](docs/README.md). The
> [Project Handbook](docs/PROJECT_HANDBOOK.md) covers requirements, setup, architecture, configuration,
> data, models, API, frontend, QA, security and maintenance. The [Status & Roadmap](docs/STATUS.md)
> tracks what is done and what is next, the [Runbook](docs/RUNBOOK.md) covers operations and
> troubleshooting, the [Phase 1 Specification](docs/PHASE_1_SPEC.md) documents the shipped
> bring-your-own-data upgrade, and the [Phase 2 Specification](docs/PHASE_2_SPEC.md) covers the
> hosted stack (M1-M3 shipped: schema/RLS, storage adapter, auth, organisations, account management
> and RBAC plus Supabase Storage mirror, durable GitHub Actions jobs, account recovery/refresh,
> health probes and security headers; Docker assets and M4-M7 still pending).

---

## 1. Quick start (Windows)

**Requirements:** Python 3.11+ (`py` launcher or `python` on PATH; tested on Python 3.11.0) and
Node.js 20+ on PATH (tested on Node 26 / npm 11). PowerShell 5.1+ on Windows 10/11; manual commands
for macOS/Linux are in the [Runbook](docs/RUNBOOK.md#3-fresh-machine-setup).

| How | What it does |
| --- | --- |
| Double-click **`run.bat`** | Starts the server in its own window and opens `http://127.0.0.1:8000/` |
| `.\run.ps1` | Same, in the current terminal (Ctrl+C stops it). Add `-Build` to rebuild the UI, `-Port 8080` for another port |
| `.\run.ps1 -Build` | Force a fresh `npm run build` before serving |

On the first run `run.ps1` creates `.venv`, installs `backend/requirements.txt`, runs `npm install`
if `frontend/node_modules` is missing, and builds the dashboard when `frontend/dist/index.html` is
missing or `-Build` is passed. After that the app starts in seconds.

> If PowerShell blocks local scripts (`running scripts is disabled on this system`), use
> `powershell -ExecutionPolicy Bypass -File .\run.ps1` or simply double-click `run.bat`. The same
> applies to `dev.ps1` and `pipeline.ps1`.

- **Dashboard:** <http://127.0.0.1:8000/>
- **Interactive API docs (Swagger):** <http://127.0.0.1:8000/docs>
- **Health check:** <http://127.0.0.1:8000/api/health>

### Development mode (hot reload)

```powershell
.\dev.ps1
```

Runs FastAPI with `--reload` on `:8000` and Vite on <http://localhost:5173> (which proxies `/api` to the
backend). Edit `frontend/src/**` and the page reloads instantly.

### Rebuild the data + models from raw

```powershell
.\pipeline.ps1            # rerun step 01 (cleaning/features) + step 02 (all models)
.\pipeline.ps1 -Download  # re-download UCI Online Retail II first
```

Then restart the backend (or run `.\run.ps1`) so the API serves the new artifacts.

### Smoke test

```powershell
# with the app running in another terminal (default target http://127.0.0.1:8000)
cd backend
..\.venv\Scripts\python.exe smoke_test.py        # 24 API checks; optional: pass another base URL
```

---

## 2. What is in the app

Six pages, all backed by real computed artifacts (no placeholder data):

| Page | Route | What you get |
| --- | --- | --- |
| **Overview** | `/` | 6 headline KPIs, insight strip, monthly revenue & orders, weekly rhythm, category donut, country bars, weekday/hour buying patterns, top products |
| **Demand Forecast** | `/forecast` | 104-week history + 12-week backtest + 8-week forecast with 80% band (P10–P90) per series (Total + 11 categories), model comparison, forecast drivers, accuracy by category |
| **Customer Segments** | `/segments` | K-Means segments on recency/frequency/monetary: segment cards with RFM profile and recommended action, customer-mix donut, revenue concentration |
| **Churn & CLV** | `/churn-clv` | Churn model comparison + calibration, predicted 12-month CLV by segment, four risk bands, priority win-back targets, and a searchable **customer explorer** with a full profile drawer |
| **Decision Simulator** | `/simulator` | Two tabs: **Pricing & Promo** (per-category price moves, 1% steps; preset discounts; optimizer; uniform discount sweep; category breakdown) and **Campaign Targeting** (eligible audience, cap by CLV, lift/discount/cost/margin, outcome by segment, sensitivity, targeted vs. blast comparison) |
| **Model Insights** | `/insights` | Segmentation quality by *k*, segment composition, price elasticity by category, pipeline/quality counts, limitations & responsible-use notes |

**Bring your own data (Phase 1 / v1.1):** the topbar workspace switcher keeps **UCI Online Retail II**
as the read-only default `demo` workspace and lets you upload your own CSV/XLSX/XLS order export or
launch one of three synthetic sample datasets (`grocery-growth`, `fashion-dtc`, `kiosk-no-customers`).
A 4-step wizard handles file upload, column mapping with auto-detection, validation preview, and
background pipeline execution with live stage progress. Unsupported modules degrade cleanly with
plain-language explanations, every analytics/simulator/explorer endpoint accepts `?workspace=<id>`,
results export to CSV or a ReportLab management PDF, and Pulse AI stays scoped strictly to the
active workspace.

**Hosted auth, organisations & RBAC (Phase 2 M2) + hosted durability (M3):**
`RP_AUTH_MODE=local`, `RP_STORAGE_MODE=local` and `RP_JOB_MODE=local` remain the defaults with no
account UI and the synthetic local owner. Setting `RP_AUTH_MODE=supabase` (or `required`) turns on
Supabase Auth through `/api/auth/login|signup|logout|me|refresh|forgot-password|resend-confirmation|reset-password`
with `HttpOnly` `sb-access-token` and `sb-refresh-token` cookies (auto-refreshed once on `401`), a
sign-in/create-account/forgot-password screen, a `/reset-password` page for recovery links, an
account menu listing organisations and roles, and backend-enforced role checks
(`viewer < editor < admin < owner`) on every private workspace route. Account management:
organisations can be created from the account menu and managed in organisation settings (rename,
member list with role change/removal, pending invitations, create/revoke invite link, owner-only
ownership transfer); invite links are single-use, stored only as SHA-256 hashes, expire after 7 days
and open the `/invite/<token>` page (no invitation email is sent - copy and share the link; the
invitee signs in with the invited email to accept). The bundled `demo` stays
publicly readable and immutable; other-organisation workspaces return 404. Setting
`RP_STORAGE_MODE=supabase` mirrors workspace versions/source/meta and staged uploads to Supabase
Storage and hydrates them lazily; setting `RP_JOB_MODE=github` (aliases `durable`, `postgres`) moves
jobs to Postgres + GitHub Actions `workflow_dispatch`, executed by
`backend/worker/run_remote_job.py`, with cancel/retry and stale-job recovery. `/api/healthz`,
`/api/readyz`, CSP/security headers and cross-origin unsafe-request checks are live. Everything
hosted is verified against fake Supabase only - no live Supabase/Vercel project is provisioned yet.
Docker assets, organisation deletion, share links, connectors, AI streaming and rate limits are later
milestones - see [docs/PHASE_2_SPEC.md](docs/PHASE_2_SPEC.md).

| Workspace switcher | Upload & column mapping |
| --- | --- |
| ![Workspace switcher](docs/screenshots/10-workspace-switcher.png) | ![Upload wizard mapping](docs/screenshots/11-upload-wizard-mapping.png) |

| Sample workspace overview | Module unavailable state |
| --- | --- |
| ![Sample workspace](docs/screenshots/13-sample-workspace-overview.png) | ![Module unavailable](docs/screenshots/14-module-unavailable.png) |

**Pulse AI assistant** (every page): the navy pulse-mark button in the bottom-right opens a chat panel
that answers questions grounded in the active workspace's trained artifacts. The panel shows a simple
readiness status only (never the provider or model name). Bring your own model key - see
[Pulse AI assistant setup](#pulse-ai-assistant-setup).

### Screenshots

| Demand Forecast | Customer Segments |
| --- | --- |
| ![Forecast](docs/screenshots/02-forecast.png) | ![Segments](docs/screenshots/03-segments.png) |

| Churn & CLV | Decision Simulator (Pricing) |
| --- | --- |
| ![Churn & CLV](docs/screenshots/04-churn-clv.png) | ![Pricing simulator](docs/screenshots/05-simulator-pricing.png) |

| Campaign Targeting | Model Insights |
| --- | --- |
| ![Targeting simulator](docs/screenshots/06-simulator-targeting.png) | ![Model insights](docs/screenshots/07-insights.png) |

<p align="center"><img src="docs/screenshots/08-mobile-overview.png" width="320" alt="Mobile view of Overview" /></p>

The layout is responsive: desktop (3/6-column grids), tablet (2 columns, collapsed sidebar), and
phone (2-column KPIs, slide-in navigation drawer).

<p align="center"><img src="docs/screenshots/09-ai-assistant.png" width="760" alt="Pulse AI assistant open on the Overview page with grounded starter prompts" /></p>

### Pulse AI assistant setup

1. Open **`.env`** in the project root (it is created automatically from `.env.example` on first run).
2. Paste your model API key after `AI_API_KEY=` and save the file.
3. Open the assistant again (or press **Check again**). No restart is needed - `.env` is re-read on
   every request.

`AI_PROVIDER=auto` (the default) picks the provider from the key prefix: `sk-...` OpenAI, `sk-ant-...`
Anthropic Claude, `AIza...` Google Gemini, `sk-or-...` OpenRouter, `gsk_...` Groq. For a local Ollama
server set `AI_PROVIDER=ollama`. `AI_MODEL` and `AI_BASE_URL` override the default model / endpoint.
The key stays local: `.env` is git-ignored. Without a key the rest of the app works normally and the
panel shows these steps, with the full path of the file to edit.

How it works: `backend/app/assistant.py` builds a compact digest of every trained artifact (KPIs,
forecast, segments, churn/CLV, elasticities and simulator baselines) plus the current page, sends it
as the system prompt through the chosen provider, and returns the reply. Chat history is kept in the
browser tab for the session only. The assistant never writes to artifacts or calls the simulators;
it is read-only decision support.

---

## 3. Data & pipeline

**Dataset:** [UCI Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii) — all
transactions of a UK-based online gift retailer, **1 Dec 2009 – 9 Dec 2011**, two Excel sheets.

```
data/raw/online_retail_II.xlsx        raw download (1,067,371 rows across both sheets)
        │
        ▼  backend/pipeline/01_prepare_data.py
data/processed/transactions.parquet   1,003,214 clean line items
data/processed/weekly_category.parquet  week × category revenue/units/orders (102 weeks)
data/processed/customer_features.parquet  full-period RFM per customer (5,852)
data/processed/customer_modeling.parquet  cutoff features + churn label + future spend (4,239)
data/processed/eda_summary.json       KPIs and chart series for the dashboard
        │
        ▼  backend/pipeline/02_train_models.py
backend/artifacts/forecast.json       forecast + backtest + bands + drivers
backend/artifacts/segments.json       K-Means segments + scatter sample
backend/artifacts/churn_clv.json      churn/CLV metrics, calibration, risk bands, targets
backend/artifacts/elasticity.json     overall + per-category price elasticities
backend/artifacts/customer_scores.parquet  per-customer segment, churn_prob, clv_pred, risk_band (5,852)
```

**Cleaning (step 01):**

| Action | Rows |
| --- | ---: |
| Raw rows (both sheets) | 1,067,371 |
| Exact duplicates removed | −34,335 |
| Cancellations / returns removed (`InvoiceNo` starts with `C`, negative quantity) | −19,104 |
| Non-product lines removed (postage, fees, adjustments, missing price) | −4,790 |
| Remaining non-positive quantity rows removed | −3,362 |
| Remaining non-positive price rows removed | −2,566 |
| **Clean line items** | **1,003,214** |

- **Clean totals:** £19,642,692.15 revenue, 39,516 orders, 5,852 identified customers, 4,877 products,
  11,187,774 units, 43 countries, average order value £497.08, repeat-customer share 72.35%,
  +3.0% YoY growth (Jan–Nov 2011 vs Jan–Nov 2010).
- **Anonymous sales:** 226,637 clean rows have no customer ID (13.1% of revenue). They are kept in
  revenue/product/country KPIs but excluded from customer-level modelling (RFM, segments, churn/CLV).
- **Categories** are derived heuristically from product-description keywords (the dataset has no
  category column). First matching rule wins; 11 categories including an "Other" bucket (~8% of revenue).
- **Cutoffs for churn/CLV:** features from **1 Dec 2009 – 30 Nov 2010**, outcomes in the following
  12 months (**1 Dec 2010 – 30 Nov 2011**). Customers must have at least one order before the cutoff →
  4,239 modelling customers.

All figures in the UI are GBP (£), the dataset's original currency.

---

## 4. Methods, validation & results

### 4.1 Demand forecasting

- **Task:** weekly revenue, 12 series (Total + 11 categories), direct multi-horizon gradient boosting
  pooled across series (`category_code` as a feature).
- **Features:** lags (1–4, 8, 52 weeks), seasonal-naive anchor (same week last year), rolling means
  (4/8/13 wks), rolling std/min/max, horizon, week-of-year/month/quarter, sin/cos seasonality,
  days to Christmas, holiday-season flag.
- **Validation:** strict temporal holdout — the evaluation model never sees the last 12 weeks
  (12 Sep – 28 Nov 2011, forecast origin 5 Sep 2011) as targets or origins. The delivered future
  model is refit on all 104 weeks.
- **Uncertainty:** 80% prediction intervals from LightGBM quantile regressors (P10 / P90), clipped at 0.

| Model (Total revenue, 12-week holdout) | WMAPE | MAE | RMSE |
| --- | ---: | ---: | ---: |
| **XGBoost (selected)** | **12.07%** | **£34,543** | £46,093 |
| LightGBM | 12.13% | £34,714 | £44,516 |
| Seasonal Naive (same week last year) | 14.78% | £42,278 | £53,730 |
| Naive (last week) | 34.59% | £98,982 | £111,928 |
| Moving Average (4 weeks) | 41.66% | £119,199 | £130,149 |

- **8-week outlook (5 Dec 2011 – 23 Jan 2012):** **£1,200,004** point forecast,
  80% band £794,885 – £1,749,937 (width £955,052).
- **Closure-week caveat:** the week of 26 Dec is a near-closed post-Christmas week (as in 2010), so
  its point forecast is tiny (£7,187) while the interval spans £0 – £124,200. The UI shows the
  interval in pounds and explains this rather than quoting a misleading percentage band.
- Category-level WMAPE ranges from ~12% (Total) to ~106% (Bath & Beauty — small, sparse, noisy);
  the Forecast page shows per-category accuracy and the model is most reliable on Total and the large
  categories.

### 4.2 Customer segmentation

- **Method:** K-Means on standardized recency (days), log1p(frequency), log1p(monetary), snapshot
  date 10 Dec 2011, 5,852 customers. `k` is chosen as the largest *k* within 0.05 silhouette of the
  best score → **k = 5** (silhouette 0.365; best is k = 3 at 0.401, but k = 5 maps to distinct,
  actionable marketing segments). R/F/M quintile scores (1–5) are shown per segment for profiling.

| Segment | Customers | Share | Historic revenue | Revenue share | Avg spend | Action |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Champions | 890 | 15.2% | £11.91M | 69.8% | £13,378 | Reward & retain — loyalty perks, early access, VIP support |
| Loyal Customers | 1,689 | 28.9% | £3.27M | 19.2% | £1,936 | Upsell & cross-sell — bundles and loyalty tiers |
| At Risk | 847 | 14.5% | £1.07M | 6.3% | £1,260 | Win-back — personalised reactivation offer |
| Occasional / Regulars | 1,348 | 23.0% | £556.5k | 3.3% | £413 | Grow — category recommendations, targeted promotions |
| Hibernating | 1,078 | 18.4% | £268.2k | 1.6% | £249 | Low-cost reactivation — broad discounts only if profitable |

### 4.3 Churn risk and customer lifetime value

- **Modelling set:** 4,239 customers (3,391 train / 848 stratified test; test churn rate 36.1%).
  18 features: recency, frequency, monetary, units, average order value, distinct products, tenure,
  average days between orders, basket size, active months, last-90-day orders/spend, UK flag, orders
  and spend per month, recency vs usual gap, recent spend/order share.
- **Churn label:** no purchase in the 12 months after the cutoff.

| Churn model | ROC-AUC | PR-AUC | Brier | Recall @ top 20% |
| --- | ---: | ---: | ---: | ---: |
| **Logistic Regression (selected)** | **0.7885** | **0.6508** | **0.1770** | **68.8%** |
| LightGBM | 0.7836 | 0.6262 | 0.1804 | 65.9% |
| XGBoost | 0.7834 | 0.6231 | 0.1802 | 65.3% |

The regularised logistic regression edges out the boosted trees on holdout AUC and is simpler and
calibrated; the calibration table (5 risk bins) shows predicted churn tracking actual churn
(4.5% → 2.9%, 18.2% → 19.3%, 35.6% → 38.2%, 51.2% → 50.9%, 68.0% → 68.8%).

**CLV** = expected spend in the next 12 months. The selected model is a **two-part ratio LightGBM**:
`CLV = P(active) × historic spend × predicted spend-growth ratio`, where the ratio regressor is
trained only on customers who stayed active.

| CLV model (holdout, 848 customers) | MAE | RMSE | R² |
| --- | ---: | ---: | ---: |
| **Two-part ratio LightGBM (selected)** | **£1,077.14** | **£5,272.90** | **0.768** |
| Two-part ratio XGBoost | £1,117.85 | £5,660.75 | 0.733 |
| Historic spend × P(active) | £1,165.14 | £5,368.52 | 0.760 |
| Historic spend baseline | £1,271.52 | £5,395.86 | 0.757 |
| Zero-spend baseline | £1,885.58 | £11,108.92 | −0.030 |

- **Portfolio:** total predicted 12-month CLV **£9.93M**, average **£1,696** across 5,852 scored customers.
- **Risk bands (all scored customers):**

| Band | Rule | Customers | Historic revenue | Avg churn prob | Avg predicted CLV |
| --- | --- | ---: | ---: | ---: | ---: |
| Low | churn prob < 25% | 2,581 | £14.83M | 8% | £3,526 |
| Medium | 25% – 50% | 1,280 | £1.19M | 38% | £427 |
| High | 50% – 75% | 1,044 | £550.6k | 59% | £206 |
| Critical | ≥ 75% | 947 | £498.7k | 86% | £68 |

- The dashboard also lists the **10 priority win-back targets** (high predicted CLV among at-risk
  customers, e.g. #16754 — Champion, 67% churn risk, £8,995 predicted CLV, £65,500 historic spend).
- The **customer explorer** lets you filter by segment, risk band, minimum churn and search by ID or
  country; clicking a row opens a profile drawer with RFM scores, behaviour, model scores and the
  segment action. When a historically high-value segment member carries high predicted churn, the
  drawer flags the tension between the two signals.

### 4.4 Price elasticity

- **Method:** within-item fixed-effects log-log regression on the weekly item panel
  (`log(units) ~ log(price)`, item means removed). Each item's weekly units are regressed on its
  average selling price, so stable differences between products (expensive vs. cheap lines) cannot
  bias the estimate.
- **Overall elasticity:** **ε = −1.934** (SE 0.008, t = −244.9) on **3,269 items** and **178,089 item-weeks**.
- **By category** (all "high" confidence, |ε| > 1, t < −3):

| Category | Elasticity | Category | Elasticity |
| --- | ---: | --- | ---: |
| Christmas | −2.420 | Home Decor | −1.877 |
| Toys & Games | −2.303 | Other | −1.873 |
| Bath & Beauty | −2.265 | Kitchen & Dining | −1.769 |
| Stationery & Party | −2.093 | Jewellery & Accessories | −1.547 |
| Garden & Outdoor | −2.058 | | |
| Lights & Candles | −2.056 | | |
| Bags & Luggage | −1.920 | | |

- **Assumption:** constant elasticity within each category, clipped to [−4, −0.5] for the simulator;
  cross-category and competitor effects are ignored. Estimates are associational (observed price
  variation, not randomised experiments).

### 4.5 Pricing & Promo Simulator

For a category with elasticity ε, a price move `d%` (positive = discount, negative = price increase)
gives price multiplier `m = 1 − d/100`, unit multiplier `m^ε`, and:

```
revenue = base_weekly_revenue × weeks × m × m^ε
profit  = revenue − (base_weekly_revenue × weeks × (1 − margin)) × m^ε
```

- **Controls:** margin on base price (1–95%, default 35%), horizon (1–52 weeks, default 4), a slider
  per category from **−25% (price increase up to +25%)** to **+50% discount** in 1% steps, plus
  presets (No change / 10% off all / 20% off all) and **Apply optimizer prices**.
- **Optimizer:** for each category independently, searches price changes from −50% (discount) to
  +25% (increase) in 1% steps to maximise profit, then applies those moves to the sliders.
- At the default 35% margin, discounts raise revenue but cut profit; the optimizer instead raises
  prices in most categories (many hit the +25% cap, Christmas +11%, Toys & Games +15%, Bath & Beauty
  +16%, Stationery & Party +24%) for **+10.69% profit** (£469.9k → £520.2k) on **−17.44% revenue**.
  The uniform discount sweep visibly shows the trade-off; at a high margin (e.g. 60%) the profit
  curve has an interior peak — the page caption changes to explain this when it applies.
- Because |ε| > 1, revenue and profit generally move in opposite directions — a deliberate insight
  of the demo, not a bug. Constant-elasticity extrapolation beyond +25% / −50% is not credible, hence
  the caps.

### 4.6 Campaign Targeting Simulator

> ⚠️ **This is a transparent what-if calculator, not an estimated uplift model.** The dataset has no
> campaign/control data, so campaign lift cannot be identified honestly. The "retention lift" slider
> is an explicit assumption, and the Sensitivity card shows how the answer changes as it varies.

- **Eligibility:** filter by segment chips, risk-band chips, a minimum churn probability slider, and
  an optional cap on customers to contact (ranked by predicted CLV). Customers with churn probability
  ≥ 100% are excluded (no remaining value to save).
- **Math:** incremental revenue = retention lift × predicted CLV (already probability-weighted by
  churn); net profit = incremental revenue × (margin − offer discount) − targeted customers × contact
  cost. ROI = net profit ÷ (discount cost + contact cost).
- **Default result** (all segments, min churn 50%, no cap, 15% lift, 10% discount, £0.75 contact
  cost, 35% margin): 1,989 targeted, **£41.8k incremental revenue, £8.97k net incremental profit,
  158% ROI**.
- **Sensitivity:** net profit is shown for retention lift 5%–40% with the current setting marked.
- **Targeted vs. blast:** contact everyone eligible vs. the capped, CLV-prioritised list. Example:
  capping at 500 customers keeps **63%** of the incremental profit while contacting **25%** of the
  audience (ROI rises from 158% to 203%).
- **By segment:** At Risk, Occasional/Regulars, Hibernating, Champions, Loyal Customers — with
  targeted count, average churn, incremental revenue, net profit and ROI.

---

## 5. Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│  React 18 + TypeScript + Vite + Recharts   (frontend/)              │
│  6 pages · shared API/formatting hooks · light glass UI design      │
└───────────────────────────────┬──────────────────────────────────────┘
                                │  /api/*  (JSON)
┌───────────────────────────────▼──────────────────────────────────────┐
│  FastAPI  (backend/app/main.py)                                      │
│   read-only analytics endpoints + 2 POST simulators                  │
│   serves the built SPA from frontend/dist (static + SPA fallback)    │
└───────────────┬───────────────────────────────┬──────────────────────┘
                │ load once (lru_cache)         │
      backend/artifacts/*.json, *.parquet   backend/app/simulator.py
                ▲                               (pure functions: pricing, targeting)
                │ produced by
      backend/pipeline/01_prepare_data.py → 02_train_models.py
                ▲
      data/raw/online_retail_II.xlsx → data/processed/*.parquet + eda_summary.json
```

The **Pulse AI assistant** lives in `backend/app/assistant.py` beside the FastAPI app: it reads `.env`,
builds the grounded context from `backend/artifacts/*` and calls the configured model provider over
HTTPS using only the Python standard library (no extra packages).

### Project layout

```
Project_retailpulse/
├─ run.ps1 / run.bat / dev.ps1 / pipeline.ps1   one-command launchers
├─ .env / .env.example                           Pulse AI key + provider config (.env is git-ignored)
├─ backend/
│  ├─ requirements.txt
│  ├─ smoke_test.py                              24 API checks
│  ├─ app/
│  │  ├─ main.py                                 FastAPI app + endpoints + auth/RBAC + SPA serving
│  │  ├─ auth.py                                 local default owner + Supabase token verification / role gates
│  │  ├─ db.py                                   zero-SDK PostgREST org/workspace/audit helpers
│  │  ├─ assistant.py                            Pulse AI: .env config, provider adapters, grounded context
│  │  └─ simulator.py                            pricing + targeting simulation math
│  ├─ pipeline/
│  │  ├─ 01_prepare_data.py                      cleaning, categories, weekly grid, RFM, EDA
│  │  └─ 02_train_models.py                      forecast, K-Means, churn/CLV, elasticity
│  └─ artifacts/                                 model outputs served by the API
├─ frontend/
│  ├─ src/pages/                                 Overview, Forecast, Segments, ChurnClv, Simulator, Insights
│  ├─ src/components/                            Layout (rail + pill tabs), Assistant (Pulse AI chat), UI primitives (cards, charts, pills…)
│  ├─ src/api.ts, types.ts, format.ts            data hooks & formatting helpers
│  ├─ src/styles.css                             light glass theme + responsive breakpoints
│  ├─ public/fonts/                              bundled Plus Jakarta Sans (woff2, offline)
│  └─ dist/                                      production build served by FastAPI
├─ data/
│  ├─ raw/                                       UCI dataset (xlsx)
│  └─ processed/                                 cleaned parquet tables + eda_summary.json
├─ docs/
│  ├─ README.md                                  documentation hub
│  ├─ PROJECT_HANDBOOK.md                        master project reference
│  ├─ STATUS.md                                  done / in progress / next + decisions
│  ├─ RUNBOOK.md                                 run, rebuild, troubleshoot, deploy
│  ├─ PHASE_1_SPEC.md                            approved bring-your-own-data specification
│  └─ screenshots/                               images used in this README
└─ models/, reports/                             reserved (empty)
```

### API endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Status + artifact presence |
| GET | `/api/healthz` | Liveness probe (`{"status":"ok"}`) |
| GET | `/api/readyz` | Readiness probe (auth config, DB when hosted, storage, durable job dispatch; `503` when unhealthy) |
| POST | `/api/auth/login` | Sign in via Supabase Auth (hosted modes) and set `sb-access-token` + `sb-refresh-token` cookies; local mode returns the synthetic owner |
| POST | `/api/auth/signup` | Create a Supabase Auth account, bootstrap a personal organisation and start a session (hosted modes) |
| POST | `/api/auth/logout` | Clear both session cookies and the token cache |
| GET | `/api/auth/me` | Current identity/mode; in hosted modes silently refreshes the access cookie with the refresh cookie when needed |
| POST | `/api/auth/refresh` | Exchange the refresh cookie for a new session cookie pair |
| POST | `/api/auth/forgot-password` | Send a Supabase Auth recovery email (generic response, no account enumeration) |
| POST | `/api/auth/resend-confirmation` | Resend the Supabase Auth sign-up confirmation email (generic response) |
| POST | `/api/auth/reset-password` | Complete a recovery link (`access_token`+`refresh_token`, PKCE `code`, or `token_hash`+`type`) and set the new password |
| GET | `/api/orgs` | List the caller's organisations with their role (hosted modes; `local` returns the local org) |
| POST | `/api/orgs` | Create an organisation; the caller becomes its `owner` (hosted modes; `local` returns `403`) |
| PATCH | `/api/orgs/{org_id}` | Rename/update an organisation (`admin`+; `local` returns `403`) |
| GET | `/api/orgs/{org_id}/members` | List members with roles and resolved emails plus `my_role` (any member) |
| PATCH | `/api/orgs/{org_id}/members/{user_id}` | Change a member's role to `viewer`, `editor` or `admin` (`admin`+ on non-owners; `owner` is `422`; self-change `400`) |
| DELETE | `/api/orgs/{org_id}/members/{user_id}` | Remove a member (`admin`+ on non-owners; self-removal `400`) |
| POST | `/api/orgs/{org_id}/transfer-ownership` | Owner-only transfer: target becomes `owner`, caller becomes `admin` |
| GET / POST | `/api/orgs/{org_id}/invites` | List pending invitations / create one (returns the single-use `/invite/<token>` path; `admin`+) |
| DELETE | `/api/orgs/{org_id}/invites/{invite_id}` | Revoke a pending invitation (`admin`+) |
| GET | `/api/invites/{token}` | Preview an invitation (organisation, email, role, expiry); `404` unknown/tampered, `410` expired |
| POST | `/api/invites/accept` | Accept an invitation as the signed-in matching email; single-use; existing members keep their role (`already_member: true`) |
| GET | `/api/overview` | KPIs, monthly/weekly series, categories, countries, weekdays, hours, top products |
| GET | `/api/forecast?series=Total` | Forecast artifact, optionally filtered to one series |
| GET | `/api/segments` | K-Means segmentation (profiles + scatter points) |
| GET | `/api/churn-clv` | Churn/CLV metrics, calibration, risk bands, targets |
| GET | `/api/customers/filters` | Available segments, risk bands, countries, totals |
| GET | `/api/customers` | Paginated explorer: `segment`, `risk_band`, `country`, `min_churn`, `max_churn`, `min_clv`, `search`, `sort`, `order`, `limit`, `offset` |
| GET | `/api/customers/{id}` | Full profile for one customer (404 if unknown) |
| GET | `/api/elasticity` | Overall + per-category elasticity estimates |
| POST | `/api/simulate/pricing` | `{discounts: {category: pct}, margin_pct, horizon_weeks}` → per-category + total economics, uniform sweep, optimizer |
| POST | `/api/simulate/targeting` | `{segments?, risk_bands?, min_churn?, max_customers?, retention_lift_pct?, offer_discount_pct?, contact_cost?, margin_pct?}` → segments, sensitivity, targeted vs. all |
| GET | `/api/insights` | Aggregated metrics + pipeline quality + limitations text (`?workspace=` optional on all analytics endpoints) |
| GET | `/api/workspaces` | List workspaces including read-only `demo` |
| POST | `/api/workspaces/uploads` | Stage CSV/XLSX/XLS upload, inspect columns, return sample rows & suggested mapping |
| POST | `/api/workspaces/uploads/{id}/preview` | Preview normalized rows, quality counts & predicted module availability |
| POST | `/api/workspaces` | Create workspace from staged upload + mapping/config and enqueue pipeline job |
| GET / PATCH / DELETE | `/api/workspaces/{id}` | Inspect, update display/analysis settings, or delete an uploaded/sample workspace (`demo` is immutable) |
| POST | `/api/workspaces/{id}/run` | Queue a pipeline rerun for the workspace (durable dispatch when `RP_JOB_MODE=github`) |
| GET | `/api/workspaces/{id}/jobs` | List recent jobs (plus `/jobs/{job_id}` for polling) |
| POST | `/api/workspaces/{id}/jobs/{job_id}/cancel` | Cancel an active job (idempotent); restores the previous ready workspace state |
| POST | `/api/workspaces/{id}/jobs/{job_id}/retry` | Queue a new job from a `failed` or `cancelled` job |
| POST | `/api/internal/jobs/callback` | Worker-only status callback authenticated with `X-RP-Worker-Token` (`RP_WORKER_SECRET`) |
| GET | `/api/samples` | List synthetic sample datasets (plus `POST /api/workspaces/samples/{sample_id}` to seed & run) |
| GET | `/api/workspaces/{id}/exports/{filename}` | Download CSV export (`forecast.csv`, `segments.csv`, `customers.csv`, `targets.csv`) |
| POST | `/api/workspaces/{id}/exports/scenario` | Download pricing or targeting scenario CSV |
| GET | `/api/workspaces/{id}/report.pdf` | Download ReportLab management summary PDF |
| GET | `/api/assistant/status` | Pulse AI configuration status (configured, provider, model - never the key) |
| POST | `/api/assistant/chat` | `{messages: [{role, content}], page?, workspace?}` → grounded assistant reply via the configured model provider |
| GET | `/docs` | Swagger UI generated from the FastAPI schema |

---

## 6. QA and verification

- **Automated backend tests:** `pytest backend/tests -q` (with `backend/requirements-dev.txt`) —
  **154 passed, 0 failed**: 79 Phase 1 tests (normalization, config/thresholds, pipeline preparation,
  synthetic samples, workspace CRUD/isolation, exports, demo parity), 6 Phase 2 M1 storage/worker
  tests, 40 Phase 2 M2 mocked-Supabase auth/RBAC matrix tests (every read route for each role,
  anonymous 401s, cross-tenant 404s, role thresholds, owner-scoped staged uploads, demo
  public-readonly, DB 503s, docs/status redaction, session revocation, `required` alias), 14
  Phase 2 M3 tests (Storage publish/hydrate/remote listing/delete + staging, durable job
  dispatch/conflict/cancel/retry, dispatch failure, stale recovery, callback secret, remote worker
  success/failure/cancelled-skip, forgot/reset/resend/refresh/logout, healthz/readyz, security
  headers, Origin CSRF, docs hidden), and 15 account-management tests (org create/rename, member
  listing, role hierarchy, removal, invitation create/list/revoke/preview/accept/expired/tampered/
  existing-member, ownership transfer + rollback, local-mode 403, DB outage 503).
- **API smoke test:** `backend/smoke_test.py` — **24/24 checks pass** (all demo endpoints, invalid
  inputs return 400, missing customer 404, pricing discounts reduce profit at 35% margin, optimizer
  uplift positive, price increases handled, targeting math consistent, unknown categories/segments rejected).
- **Frontend build:** `tsc -b && vite build` passes with no type errors (`index-BOLjnMsF.css` 105.77 kB,
  `index-DGPIlkIU.js` 930.97 kB; gzip JS ~251 kB).
- **Browser QA:** every page verified in headless Chromium at 1440×1000, 1280×720, 1024×900,
  768×1000 and 390×844 — **zero console errors**, no horizontal page overflow, no clipped topbar tabs.
- **Phase 2 M2 browser QA:** local mode (`1440×1000`, `390×844`) unchanged with no account UI; hosted
  mode against a local fake Supabase stack verified sign-in error, sign-up -> personal org, read-only
  demo preview, viewer/editor/admin/owner gating, account menu, owner-only workspace deletion,
  hosted sample creation and mobile layout with zero console errors and zero overflow.
- **Account-management browser QA (fake Supabase):** organisation rename, member role change + revert,
  invite create/copy-link, invite revoke, inviting a new member and accepting the link at
  `/invite/<token>` (new org + workspaces visible immediately), member removal, ownership transfer
  to an admin and back, creating a new organisation from the account menu, and the viewer read-only
  organisation settings view (no role selects, remove/transfer buttons or invite form).
- **Recent QA fix:** hiding `.range-pill` at `≤1560px`, hiding `.live-pill` at `≤1360px`, tightening
  `.top-tab` padding at `≤1560px`, and shortening the `ready_with_warnings` topbar pill to
  `Some modules limited` resolved desktop tab clipping after adding the workspace switcher and `Report` button.
- **Interactions tested:** forecast series switching, simulator presets / optimizer / margin changes
  / targeting chip filters / customer cap / targeted-vs-blast comparison, customer explorer
  search / filter / sort / pagination / drawer open / Escape close, responsive drawer navigation.
- **Pulse AI assistant:** provider adapters (OpenAI-compatible, Anthropic, Gemini) exercised against a
  local mock model endpoint, covering grounded system prompt + current page, multi-turn history, 401 and
  connection failures, retry, 400 validation and 503 when no key is configured, plus a live reply through
  the configured gateway. UI checked at 1440x1000 and 390x844: setup card, readiness header (provider
  and model name never shown), suggestion chips per page, markdown rendering (headings, bold, lists,
  inline code), typing indicator, error bubble, session persistence across navigation and Escape close.
  Live provider replies require your own key (see Pulse AI assistant setup).
- **Bugs found and fixed during QA:**
  - Pricing simulator clamped negative discounts (price increases) to 0 → "Apply optimizer prices"
    did nothing; fixed clamp to −25…+50, aligned the sweep to 0–50%, added a smoke check.
  - Price-elasticity chart had a reversed axis and bars anchored to the wrong edge → rebuilt on
    absolute elasticity with a 0–2.6 axis and true ε in the tooltip.
  - Insights segment table was clipped → merged customers/share, compact table.
  - Targeting "Outcome by segment" and sensitivity tables clipped inside a 2-column grid → stacked
    full-width with a horizontal cost breakdown strip.
  - Forecast "Band width %" column gave absurd numbers for the near-closed 26 Dec week → replaced
    with the absolute P90−P10 range plus a plain-language caveat.
  - Explorer filter controls wrapped awkwardly; KPI cards at in-between widths left orphan cards →
    tuned grid breakpoints (2×2 at ≤1380 for 4-card KPIs, centred 3+2 for 5-card KPIs).
  - Drawer recommended action could contradict a high churn score for a Champion/Loyal customer →
    added a "read both signals together" note.
  - Hard-coded "11 categories" KPI → now derives from data.

---

## 7. Limitations & responsible use

- **No campaign/control data.** The dataset records transactions, not marketing treatments, so uplift
  cannot be estimated honestly. The targeting simulator is a transparent what-if calculator with
  explicit assumptions (retention lift, contact cost, discount), not a causal uplift model. Validate
  with A/B tests before spending.
- **Elasticity is constant and associational.** Within-item fixed effects remove stable product
  differences, but observed price variation is not randomised. Extrapolating beyond +25% price
  increases or −50% discounts is not credible, which is why the optimizer is capped there.
- **No competitor, seasonality-interaction, or cross-category effects** in the pricing simulator.
- **Churn/CLV are 12-month-ahead estimates** from purchase history up to the snapshot; use as
  decision support, not certainty. Segment labels describe historical RFM value — a Champion can
  still have high predicted churn, which is why both signals are shown together.
- **Categories are heuristic** (keyword rules on product descriptions) and the dataset contains only
  one retailer's transactions over two years, so results do not generalise to other retailers
  without retraining.
- **CLV is spend-based** (revenue, not margin); margins are a single user input, not product-level costs.
- **Pulse AI replies are LLM-generated.** They are grounded in the same trained artifacts as the
  dashboard, but a model can still misread or omit details, and hand calculations for hypothetical
  price or campaign scenarios are estimates. Treat replies as decision support and check the source
  page before acting.
- **Hosted auth/RBAC, account management and M3 durability are staging-ready code, not a live
  service.** Supabase Auth verification, org roles, account management (org create/rename, member
  roles/removal, invitations, ownership transfer), audit hooks, Supabase Storage mirroring, durable
  Postgres jobs, the GitHub Actions worker and auth recovery/refresh were tested against in-memory
  mocks and a local fake Supabase (Auth + PostgREST + Storage) stack, not a real Supabase/Vercel
  project or a real GitHub Actions dispatch; RLS policies and migrations `0001`/`0002` have not run
  on live Postgres, Storage buckets and Auth redirect/SMTP settings are not provisioned, and
  recovery emails are untested end-to-end. Invitations send no email (share the `/invite/<token>`
  link manually), organisation deletion is not built, and share links/connectors/Docker assets are
  not built yet. `RP_AUTH_MODE=local` has no auth and must not be exposed publicly.
- **GDPR/ethics:** customer IDs are anonymised integers from the public dataset; no personal data is used.

---

## 8. Reproducibility notes

- Random seed 42 for K-Means and train/test splits; temporal holdout for the forecast; stratified
  split for churn/CLV.
- Environment used: Windows 11, Python 3.11.0 (`.venv`; dependency pins recorded on 3.12 in
  `requirements.txt`), Node 26.1.0 / npm 11.13.0; pinned Python packages in
  `backend/requirements.txt`.
- Full pipeline runtime: roughly several minutes (the Excel parsing of 1.07M rows dominates);
  serving the app is instant because the API loads cached artifacts. Restart the backend after a
  pipeline run so the in-memory caches reload.
- Git repository: `main` tracks `origin` at
  <https://github.com/lavanyasangeeth22/final_project>. Processed data, model artifacts and
  `frontend/dist` are committed; `data/raw/`, `data/workspaces/`, `.gstack/` and `.env` are
  git-ignored. See the [documentation index](docs/README.md) for the full handover and contribution guide.
