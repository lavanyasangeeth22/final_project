# RetailPulse — Status, Decisions & Roadmap

> Point-in-time snapshot. Re-verify with the commands in [RUNBOOK.md](RUNBOOK.md) before relying
> on it on another machine.

| | |
| --- | --- |
| **Last updated** | 2026-12-26 |
| **Code baseline** | `main` at `86c6118` (`86c6118bf7ecb5cc0031d0968acfbd9fbe82f79a`), pushed to `origin` |
| **Pending change described here** | Documentation pack (`docs/README.md`, handbook, status, runbook, Phase 1 spec) + README refresh |
| **Current release** | RetailPulse v1.0 — single-retailer analytics demo on UCI Online Retail II |
| **Next approved work** | Phase 1 — bring your own data ([specification](PHASE_1_SPEC.md)); **not implemented yet** |

## 1. What is going on now (plain English)

RetailPulse v1.0 is a stable, complete **single-retailer demo**. All six analytics pages, both
simulators, the customer explorer, the light-glass responsive UI and the optional Pulse AI assistant
work. The most recent code change (`86c6118`) replaced the generic sparkle/purple assistant icon
with the navy ribbon-`P` mark and removed provider/model names from the assistant panel UI.

The product gap is input: every visitor still sees the same public UCI dataset. The agreed next
engineering phase is **Phase 1 — "bring your own data"**: workspaces, CSV/Excel upload, column
mapping, isolated pipeline runs, exports and an assistant grounded in the active workspace. That
phase was approved in conversation; **no Phase 1 code has been written**. Its implementation brief
is in [PHASE_1_SPEC.md](PHASE_1_SPEC.md). This documentation pack is the current change.

## 2. Verified health snapshot (2026-12-26)

| Check | Result |
| --- | --- |
| Frontend production build (`npm run build`: `tsc -b && vite build`) | **Pass** — `dist/index.html`, `assets/index-CKFQrAGa.css` (58.23 kB), `assets/index-yUVDQJB_.js` (776.11 kB) |
| API smoke test (`backend/smoke_test.py`) against local server | **24 PASS / 0 FAIL** |
| `GET /api/health` | `status: "ok"`, all five artifacts `true`, `scored_customers: 5852` |
| Local AI configuration (`GET /api/assistant/status`) | `configured: true`; key held only in git-ignored `.env` (not printed/committed) |
| Live assistant chat | Verified end-to-end through the locally configured gateway (grounded revenue/churn/pricing replies) |
| Assistant UI model hiding | Verified: header reads `Grounded in your data`; panel text contains no provider/model name |
| Browser QA (headless Chromium) | 1440×1000 and 390×844 verified for the redesigned assistant; earlier full-site QA at 1440×1000, 1280×720, 1024×900, 768×1000, 390×844 with zero console errors |
| Screenshots (`docs/screenshots/01`–`09`) | Refreshed with the current build and committed at `86c6118` |
| Git working tree before docs | Clean; local `main` == remote `main` at `86c6118` |

These are local verification results, not a CI guarantee. No CI pipeline exists yet.

## 3. What has been done

### Product and UI

- [x] Light-glass responsive dashboard with sidebar rail, pill top tabs, mobile navigation drawer.
- [x] **Overview:** KPIs, insight strip, monthly revenue/orders, weekly rhythm, category donut,
      country bars, weekday/hour patterns, top products.
- [x] **Demand Forecast:** Total + 11 category series, 12-week backtest and 8-week forecast with
      P10–P90 band, model comparison, drivers, per-category accuracy, near-closed-week caveat.
- [x] **Customer Segments:** K-Means (k=5) RFM profiles, actions, mix, revenue concentration,
      scatter.
- [x] **Churn & CLV:** model comparisons, calibration, segment CLV, risk bands, priority win-back
      targets, searchable/filterable/sortable/paginated customer explorer, full profile drawer with
      signal-conflict note.
- [x] **Decision Simulator:** Pricing & Promo tab (sliders, presets, margin, horizon, optimizer,
      uniform discount sweep, category breakdown) and Campaign Targeting tab (chips, churn
      threshold, CLV-ranked cap, lift/discount/contact cost/margin, segment outcomes, sensitivity,
      targeted vs blast).
- [x] **Model Insights:** methods, holdout metrics, feature importance, silhouette by k, elasticity
      chart, pipeline/quality counts, limitations.
- [x] **Pulse AI assistant:** floating launcher, chat panel, grounded artifact digest + current
      page, suggestion chips, markdown-lite replies, typing indicator, error bubble/retry, setup
      card when unconfigured, session persistence, Escape close.
- [x] Provider adapters (OpenAI-compatible incl. OpenRouter/Groq/Ollama, Anthropic, Gemini) using
      stdlib HTTP only; `.env` auto-created from template, re-read per request.
- [x] Redesigned assistant mark (navy tile/circle + cyan→blue→indigo ribbon `P`), removed pulsing
      badge; panel header hides provider/model and shows readiness status only.
- [x] README updated with assistant feature/setup, screenshots refreshed.

### Data, models and backend

- [x] Reproducible two-step pipeline on UCI Online Retail II (1,067,371 raw rows → 1,003,214 clean
      line items, 5,852 customers, 11 categories).
- [x] Forecast selected XGBoost: 12.07% WMAPE on 12-week Total holdout; 8-week outlook with 80%
      band.
- [x] K-Means segmentation: k=5, silhouette 0.365.
- [x] Churn selected Logistic Regression: ROC-AUC 0.7885; CLV two-part ratio LightGBM: holdout
      R² 0.768; risk bands and priority targets.
- [x] Within-item fixed-effects elasticity: overall −1.934; per-category estimates with confidence.
- [x] Pure-function pricing/targeting simulators plus query/filter/pagination endpoints.
- [x] FastAPI validation, caching, CORS, SPA static serving; Swagger at `/docs`.
- [x] 24-check API smoke test, all passing.

### Documentation and QA

- [x] README model results, limitations and setup (some stale statements fixed with this docs pack).
- [x] Browser QA plus mock/live assistant checks; QA regression fixes recorded in handbook §11.3.
- [x] Documentation hub + handbook + status + runbook + Phase 1 spec (this change).
- [ ] Automated frontend tests, pipeline tests, CI workflow, container image — not started.
- [x] Fixed README's old "not a git repository", Python 3.12 requirement and first-run build
      wording in this documentation change.

## 4. What is in progress / not done

| Item | State |
| --- | --- |
| Phase 1 — bring your own data (workspaces, upload, mapping, jobs, exports, adaptive pipeline) | **Approved, specified, not implemented** |
| Phase 1 decisions listed in [PHASE_1_SPEC.md §11](PHASE_1_SPEC.md#11-decisions-to-lock-before-coding) | Open — proposed defaults given; confirm at kickoff |
| Automated tests beyond `smoke_test.py` + CI | Not started |
| Phase 2 — accounts, roles, sharing, connectors, scheduled refresh | Not started |
| Phase 3 — benchmarks, integrations, public API, monitoring | Not started |
| Public hosting / deployment hardening | Not started (no Dockerfile; app is localhost-oriented and unauthenticated) |

## 5. Decisions recorded

| Decision | Rationale / consequence |
| --- | --- |
| Default dataset is UCI Online Retail II; keep it as the demo workspace | Real, public, reproducible showcase; avoids requiring user data to demo |
| AI config in project-root `.env`, git-ignored, re-read every request; `.env.example` committed | One simple file for the user; no restart; no secret in git |
| Provider auto-detected from key prefix with explicit `AI_PROVIDER` / `AI_MODEL` / `AI_BASE_URL` overrides | Works with OpenAI-compatible gateways, Anthropic, Gemini, OpenRouter, Groq, Ollama without SDK dependencies |
| Assistant never displays provider/model in the panel UI | Product decision; diagnostics remain in API JSON only, error messages may still mention provider names |
| Assistant mark is a navy tile/circle with continuous gradient ribbon `P` (`PulseMark`), replacing sparkles | Sleeker brand identity; applied to launcher, header, empty state, avatars |
| Assistant is read-only and grounded in a cached artifact digest + current page | Prevent hallucinated numbers and any mutation of model outputs; replies still need human judgement |
| Simulators are transparent pure functions with capped ranges (−50% discount…+25% price increase) | Constant-elasticity extrapolation outside the caps is not credible; targeting lift is an explicit assumption |
| Scale/quality fixed to the UCI data for now (GBP, heuristic categories, fixed cutoff windows) | Phase 1 must parameterise these per workspace |
| Windows PowerShell launchers are the primary path; manual commands documented for other OSes | Target environment is Windows; no cross-platform scripts committed yet |
| `frontend/dist/` and processed/artifact data are committed; raw dataset and `.env` are ignored | App runs immediately with Python deps only; that is why rebuilds must be committed |
| No database/queue in v1; files + in-process caches | Simplicity; restart backend after pipeline runs; Phase 1 adds workspace storage + jobs |
| Phase 1 follows the approved "bring your own data" scope; auth/multi-tenant belongs to Phase 2 | Ship useful own-data analysis quickly without pretending to be a secure multi-user SaaS |

## 6. Known limitations and technical debt

- **Single retailer:** the fixed dataset and heuristic categories cannot answer for another store
  until Phase 1.
- **No auth / open CORS / open Swagger:** do not host publicly with private data yet.
- **No background job infrastructure:** training is a manual CLI pipeline; restart needed to refresh
  cached artifacts.
- **Associational models:** elasticity is not causal; targeting is not an uplift model; churn/CLV
  are estimates (see handbook §12).
- **Environment drift in docs:** local `.venv` is Python 3.11.0 while `requirements.txt` header
  says tested on 3.12; README requirement raised Python 3.12 previously. Handbook now records both
  accurately; pin/choose the supported minimum when CI is added.
- **No CI / no automated frontend or pipeline tests.** Assistant endpoints are not in `smoke_test.py`.
- **Large committed build:** JS bundle ~758 KB triggers Vite's default warning threshold (raised to
  1200 KB in config); consider code-splitting later.
- **Assistant support limits:** request body max 40 messages, backend trims history to 16 messages /
  16k chars; provider timeout 75 s; status endpoint exposes local `config_path`, provider and model.
- **Reserved empty folders:** `models/`, `reports/figures/` exist but are unused.
- **No deployment assets:** no Dockerfile, reverse-proxy config, process manager unit or CI workflow.
- **Stale README statements** about git/Python/first-run build are corrected in this docs commit;
  README's detailed metrics may still become outdated if the pipeline is rerun with new data — keep
  them in sync.

## 7. Open questions to settle during Phase 1

Full list with proposed defaults is in [PHASE_1_SPEC.md §11](PHASE_1_SPEC.md#11-decisions-to-lock-before-coding).
Summary:

1. Minimum history/customer/series thresholds for each module, and whether short datasets disable
   modules or use shorter windows.
2. Returns/cancellations policy for generic uploads and whether exact duplicate removal is default.
3. Category fallback when no category column is mapped (keyword rules vs simple `Other`/top-N).
4. Currency list/symbols and default margin stored per workspace.
5. Export delivery: CSV + server-side PDF (new dependency) vs print-optimised HTML.
6. Upload limits/retention and confirmation that Phase 1 remains local single-user until Phase 2
   auth/TLS.

## 8. How to re-check status

```powershell
# from project root
git status --short
git log --oneline -6
.\.venv\Scripts\python.exe backend\smoke_test.py          # needs backend running on :8000
Invoke-RestMethod http://127.0.0.1:8000/api/health | ConvertTo-Json -Depth 4
Invoke-RestMethod http://127.0.0.1:8000/api/assistant/status |
  Select-Object configured, config_file, reason            # avoids printing provider/model
Get-Content frontend\package.json | Select-String '"build"'
```

For build, browser QA, troubleshooting, deployment and rollback procedures see [RUNBOOK.md](RUNBOOK.md).

## 9. Update rule

Update this file whenever something ships, a decision is made, verification fails/passes on a new
commit, or roadmap scope changes. Keep the top table's date and baseline commit current; never
record secrets, keys or private dataset contents here.
