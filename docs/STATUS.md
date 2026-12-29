# RetailPulse - Status, Decisions & Roadmap

> Point-in-time snapshot. Re-verify with the commands in [RUNBOOK.md](RUNBOOK.md) before relying
> on it on another machine.

| | |
| --- | --- |
| **Last updated** | 2026-12-29 |
| **Code baseline** | `main` at `fa3eda7` (Phase 2 M1) + Phase 2 M2 (auth, orgs & RBAC) |
| **Current release** | RetailPulse v1.2 - local multi-workspace analytics + Phase 2 M2 hosted auth, organisations & RBAC |
| **Next approved work** | Phase 2 M3+ (durable worker/containers, share links, white-label PDF, connectors, workspace AI streaming) and connecting a real Supabase project for staging |

## 1. What is going on now (plain English)

RetailPulse **Phase 1 - "bring your own data"** stays intact: the read-only **UCI Online Retail II**
`demo` workspace, CSV/XLSX/XLS uploads, three synthetic sample datasets, column mapping, isolated
background pipeline jobs, module-unavailable states, CSV/PDF exports and the workspace-grounded Pulse
AI assistant all work exactly as before in the default `RP_AUTH_MODE=local`.

**Phase 2 M2 - Auth, orgs & RBAC** is now implemented while keeping `local` mode the default for dev,
CI and demos:

- **Backend (`backend/app/auth.py`, `db.py`, `main.py`).** `RP_AUTH_MODE=supabase` (and its strict
  alias `required`, which also demands `SUPABASE_SERVICE_ROLE_KEY`) turns on mandatory Supabase Auth.
  The API proxies `POST /api/auth/login`, `POST /api/auth/signup`, `POST /api/auth/logout` and
  `GET /api/auth/me` with stdlib HTTP, sets an `HttpOnly; SameSite=Lax` `sb-access-token` cookie, and
  reads the token from that cookie or `Authorization: Bearer`. Tokens are verified server-side via
  Supabase `/auth/v1/user` with a short TTL cache that is flushed on logout. `GET /api/orgs` lists
  the caller's organisations with their role, and a personal organisation (owner membership) is
  bootstrapped on first login/signup.
- **RBAC on every private route.** `require_workspace_role` enforces the role ladder
  `viewer < editor < admin < owner`: missing/invalid token -> `401`; unknown workspace or another
  organisation's workspace -> `404` `Workspace not found.` (no existence leak); insufficient role ->
  `403`; unreachable PostgREST -> `503`. The built-in `demo` stays publicly readable and immutable.
  Uploads, sample creation and new workspaces require `editor`+ anywhere (`require_editor`). A
  middleware guard also checks the `?workspace=` query parameter, so every query-scoped analytics and
  simulator route is covered. New workspaces are registered in the `workspaces` table and settings /
  create / delete / run actions write best-effort `audit_events` rows.
- **Hosted hardening.** `RP_ALLOWED_ORIGINS` comma allow-list (empty = same-origin only, credentials
  only for explicit origins); `/docs`, `/redoc`, `/openapi.json` return `404`; assistant status returns
  only `configured` + `reason` (no provider, model, or config paths); the session cookie gets
  `Secure` unless `RP_INSECURE_COOKIES=1`.
- **Frontend.** Hosted mode now shows a full-screen sign-in / create-account screen (plus
  "Explore the read-only demo without signing in" preview and a topbar `Sign in` action), an account
  menu listing organisations and roles with `Sign out`, role chips on each workspace in the switcher,
  and role-gated controls: viewers get read-only notices and disabled Add data / Settings / rerun
  actions, and the Settings danger zone is owner-only. In `local` mode no account UI is rendered and
  nothing changes.

Verified locally with mocked Supabase (`backend/tests/test_phase2_m2.py`, in-memory Auth + PostgREST
fake) and browser QA against a local fake Supabase stack (sign-up, sign-in error, demo preview,
viewer / editor / admin / owner gating, owner deletion, hosted sample workspace creation, mobile).
Nothing has been deployed to a real Supabase project or Vercel yet.

## 2. Verified health snapshot (2026-12-29)

| Check | Result |
| --- | --- |
| Frontend production build (`npm run build`: `tsc -b && vite build`) | **Pass** - `dist/index.html` (0.91 kB), `assets/index-CBXe-WLO.css` (99.80 kB), `assets/index-pwvwQMJq.js` (898.68 kB) |
| Backend automated suite (`pytest backend/tests -q`) | **125 passed, 0 failed** (79 Phase 1 + 6 M1 + 40 M2 tests; upstream Starlette `TestClient` deprecation notice only) |
| API smoke test (`backend/smoke_test.py`) | **24 PASS / 0 FAIL** against fresh uvicorn in `local` mode (`demo` parity unchanged); wired into `.github/workflows/ci.yml` |
| `GET /api/health` (local) | `status: "ok"`, all five demo artifacts `true` |
| `GET /api/auth/me` (local) | `{"mode":"local","authenticated":true,"user":{"id":"local-owner","email":"local@retailpulse.invalid","role":"owner","is_local":true}}` |
| `GET /api/orgs` (local) | `{"items":[{"id":"local","name":"Local Workspace","slug":"local","role":"owner"}]}` |
| Browser QA - local mode | `1440x1000` and `390x844`: zero horizontal overflow, zero console errors, topbar tabs fit, no account UI, switcher copy still "saved on this machine" |
| Browser QA - hosted mode (fake Supabase) | `1440x1000` and `390x844`: auth screen, wrong-password error, sign-up -> personal org, demo preview banner, viewer / editor / admin / owner gating, account menu, owner deletion -> fallback to demo, hosted sample workspace creation + registration, zero overflow / console errors |
| Git working tree | M2 commit on `main` (backend + tests + frontend source + rebuilt `dist` + docs); `data/workspaces/` and `.env` untouched / ignored |

These are local verification results, not a CI guarantee for hosted mode. `RP_AUTH_MODE=supabase`
was exercised against the in-repo mocked-Supabase tests and a local fake Supabase server, not a live
Supabase project.

## 3. What has been done

### Product and UI

- [x] Light-glass responsive dashboard with sidebar rail, pill top tabs, mobile navigation drawer.
- [x] **Overview:** KPIs, insight strip, monthly revenue/orders, weekly rhythm, category donut,
      country bars, weekday/hour patterns, top products.
- [x] **Demand Forecast:** Total + 11 category series, 12-week backtest and 8-week forecast with
      P10-P90 band, model comparison, drivers, per-category accuracy, near-closed-week caveat.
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
- [x] Redesigned assistant mark (navy tile/circle + ribbon `P`), removed pulsing badge; panel header
      hides provider/model and shows readiness status only.
- [x] **Phase 2 M2 UI:** sign-in / create-account screen with demo preview, account menu
      (organisations + roles + Sign out), role chips in the workspace switcher, read-only notices and
      disabled edit/rerun/upload controls for viewers, owner-only delete danger zone, hosted-mode
      copy instead of "on this machine" wording.

### Data, models and backend

- [x] Reproducible two-step pipeline on UCI Online Retail II (1,067,371 raw rows -> 1,003,214 clean
      line items, 5,852 customers, 11 categories).
- [x] Forecast selected XGBoost: 12.07% WMAPE on 12-week Total holdout; 8-week outlook with 80%
      band.
- [x] K-Means segmentation: k=5, silhouette 0.365.
- [x] Churn selected Logistic Regression: ROC-AUC 0.7885; CLV two-part ratio LightGBM: holdout
      R2 0.768; risk bands and priority targets.
- [x] Within-item fixed-effects elasticity: overall -1.934; per-category estimates with confidence.
- [x] Pure-function pricing/targeting simulators plus query/filter/pagination endpoints.
- [x] FastAPI validation, caching, CORS, SPA static serving; Swagger at `/docs` (local mode only).
- [x] 24-check API smoke test, all passing.

### Phase 1 - bring your own data

- [x] Workspace store (`backend/app/workspaces.py`), read-only `demo` wrapper, versioned storage under
      git-ignored `data/workspaces/`, CRUD + settings API.
- [x] Upload intake & column mapper (`backend/app/uploads.py`, `backend/pipeline/normalize.py`) for
      CSV/XLSX/XLS with sheet switching, auto-suggestions, preview validation, and quality report.
- [x] Parameterised pipeline (`backend/pipeline/01_prepare_data.py`, `02_train_models.py`,
      `common.py`, `run_workspace.py`) with adaptive windows, categories, currency metadata, and
      per-module availability manifests.
- [x] Subprocess background jobs (`backend/app/jobs.py`) with stage progress, atomic publish, and
      startup recovery for interrupted jobs.
- [x] Exports (`backend/app/exports.py`): CSV exports (`forecast`, `segments`, `customers`,
      `targets`, `scenario`) and ReportLab management PDF (`report.pdf`).
- [x] Three deterministic synthetic sample datasets (`backend/samples/`): `grocery-growth`,
      `fashion-dtc`, and `kiosk-no-customers`.
- [x] Workspace-scoped API endpoints (`?workspace=` on analytics/simulator/explorer/health) and
      workspace-scoped Pulse AI digest, warning banner, and adaptive suggestion chips.
- [x] Frontend workspace switcher, 4-step upload/mapping/review/run wizard, job progress view,
      settings/delete modal, module-unavailable cards, currency-aware formatting, and desktop/mobile
      topbar responsiveness fix.

### Phase 2 - M1 foundation (commit `fa3eda7`)

- [x] Locked free-tier stack in [PHASE_2_SPEC.md](PHASE_2_SPEC.md): Vercel Hobby + Supabase Free +
      GitHub Actions.
- [x] `supabase/migrations/0001_phase2_schema.sql`: `organisations`, `memberships`, `workspaces`,
      `workspace_versions`, `jobs`, `share_links`, `connectors`, `connector_runs`,
      `workspace_ai_configs`, `ai_usage_ledger`, `audit_events` with RLS policies and storage buckets.
- [x] Zero-SDK storage adapter (`backend/app/storage.py`: local + Supabase REST, 50 MB cap, path
      traversal guards), `api/index.py`, `vercel.json`, `backend/requirements-vercel.txt`.
- [x] ML worker workflow (`.github/workflows/train-workspace.yml`) and Phase 2 M1 tests.

### Phase 2 - M2 auth, orgs & RBAC (this commit)

- [x] `backend/app/db.py`: PostgREST helper (`rest_request`), `list_user_orgs`,
      `get_workspace_org_role`, `ensure_personal_org` (with rollback of orphan orgs),
      `register_workspace` (upsert), `soft_delete_workspace`, `log_audit_event` (best effort).
- [x] `backend/app/auth.py`: `auth_mode` / `auth_enabled`, `validate_auth_config` fail-fast,
      `require_user`, `optional_user`, `require_editor`, `require_workspace_role`, fixed Supabase
      auth error mapping, `required` alias, token cache clear.
- [x] `backend/app/main.py`: CORS allow-list, docs/OpenAPI block, `?workspace=` middleware guard,
      role checks on every workspace route, auth + orgs endpoints, filtered `GET /api/workspaces`
      (adds `role`), audit events, redacted assistant status in hosted modes, `exports/scenario`
      kept as a viewer-level read-only action. Staged uploads are owner-scoped in hosted modes:
      `GET`/preview/create require `editor`+ and return `404` for another user's upload (`403` for
      viewers), with failed cross-user attempts leaving the owner's staged file untouched.
- [x] Frontend: `frontend/src/auth.tsx` (`AuthProvider`, `useAuth`, role helpers),
      `components/AuthScreen.tsx`, `components/AccountMenu.tsx`, role-gated `workspace.tsx`
      (`canCreateWorkspace`, `canEditActive`, `canDeleteActive`), `Layout`, `WorkspaceSwitcher`,
      `SettingsModal`, `UploadWizard`, `ui.tsx`, `api.ts` (`credentials: "include"`, auth/org types),
      rebuilt `frontend/dist`.
- [x] `backend/tests/test_phase2_m2.py`: mocked-Supabase auth & RBAC matrix (read endpoints x every
      role, anonymous 401s, cross-tenant 404s, patch/run/delete thresholds, owner-scoped staged
      uploads, demo public-readonly, 503s, docs/status hiding, registration + audit, org rollback, `required`
      alias, error mapping, revoked session).
- [x] Browser QA in local mode and hosted mode against a local fake Supabase stack.

### Documentation and QA

- [x] README model results, limitations and setup.
- [x] Browser QA across desktop + mobile viewports, zero console errors, screenshots `01`-`18`.
- [x] Documentation hub + handbook + status + runbook + Phase 1 spec + Phase 2 spec updated; Phase 2
      §3 security modes, §4 enforcement note, §7 API status, §9 matrix tests and §10 milestones
      reflect M1-M2.
- [x] GitHub Actions CI workflow (`.github/workflows/ci.yml`: frontend build + backend `pytest` + API smoke test).
- [ ] Automated frontend tests, container image, live Supabase/Vercel staging deployment - not started.
- [ ] Hosted-mode screenshots in `docs/screenshots/` - not added yet (QA captures were local temp files).

## 4. What is in progress / not done

| Item | State |
| --- | --- |
| Phase 2 M1 - schema/RLS, storage adapter, Vercel config, ML worker | **Done** (`fa3eda7`) |
| Phase 2 M2 - auth, orgs & RBAC, role-gated frontend | **Done** (`125/125` pytest, browser QA local + fake Supabase) |
| Phase 2 M3 - durable worker & containers | Not started |
| Phase 2 M4 - share links & white-label PDF | Not started |
| Phase 2 M5 - connectors (S3 CSV + Shopify) | Not started |
| Phase 2 M6 - workspace AI keys, budgets & streaming | Not started |
| Phase 2 M7 - hardening, rate limits, E2E, release | Not started |
| Invitations, member management, org settings, ownership transfer | Not built yet (no endpoints; listed in PHASE_2_SPEC §7) |
| Real Supabase project + Vercel deployment | Not started (only mocked/fake Supabase verified locally) |
| Automated frontend tests | Not started |
| Phase 3 - benchmarks, integrations, public API, monitoring | Not started |

## 5. Decisions recorded

| Decision | Rationale / consequence |
| --- | --- |
| `RP_AUTH_MODE=local` stays the default and is byte-for-byte unchanged in behaviour | Local demos, CI smoke tests and Phase 1 flows keep working offline; synthetic `local-owner` identity |
| Hosted auth = Supabase Auth (JWT verified via `/auth/v1/user`), no custom sessions/passwords | Keeps zero-SDK stdlib HTTP backend; no `RP_SESSION_SECRET`, `DATABASE_URL` or Argon2id code to maintain; `required` = `supabase` + service-role key requirement |
| Role checks live in the backend; the UI only mirrors them | Every private route calls `require_workspace_role` (plus a `?workspace=` middleware guard); frontend flags shape the interface and never grant access |
| Cross-tenant / unknown workspace -> `404` (`Workspace not found.`) | Prevents leaking whether a workspace ID exists in another organisation |
| `demo` workspace is public and read-only in every mode | Portfolio showcase and anonymous "Explore the read-only demo" preview keep working without an account |
| `viewer < editor < admin < owner`; uploads/samples/workspace creation need `editor`+ anywhere | Simple, testable ladder; `owner` alone can delete workspaces; admin currently has no extra workspace-level powers until connectors/invites ship |
| Self-serve signup bootstraps a personal organisation (owner membership) | New users can immediately create workspaces; `ensure_personal_org` rolls back orphan orgs if membership insert fails |
| Hosted CORS is an explicit allow-list (`RP_ALLOWED_ORIGINS`); empty = same-origin | Safe Vercel same-origin default; `*` retained only in local mode |
| Hosted `/docs` returns 404 and assistant status exposes only `configured` + `reason` | Reduces attack surface and keeps provider/model names out of hosted clients |
| Scenario export POST is treated as a read-only simulator/export action | Same as demo behaviour in Phase 1; all other writes follow the role ladder |
| Default dataset is UCI Online Retail II; keep it as the demo workspace | Real, public, reproducible showcase; avoids requiring user data to demo |
| AI config in project-root `.env`, git-ignored, re-read every request; `.env.example` committed | One simple file for the user; no restart; no secret in git |
| Provider auto-detected from key prefix with explicit `AI_PROVIDER` / `AI_MODEL` / `AI_BASE_URL` overrides | Works with OpenAI-compatible gateways, Anthropic, Gemini, OpenRouter, Groq, Ollama without SDK dependencies |
| Assistant never displays provider/model in the panel UI | Product decision; diagnostics remain in API JSON only in local mode |
| Assistant mark is a navy tile/circle with continuous gradient ribbon `P` (`PulseMark`) | Sleeker brand identity; applied to launcher, header, empty state, avatars |
| Assistant is read-only and grounded in a cached artifact digest + current page | Prevent hallucinated numbers and any mutation of model outputs; replies still need human judgement |
| Simulators are transparent pure functions with capped ranges (-50% discount..+25% price increase) | Constant-elasticity extrapolation outside the caps is not credible; targeting lift is an explicit assumption |
| Windows PowerShell launchers are the primary path; manual commands documented for other OSes | Target environment is Windows; no cross-platform scripts committed yet |
| `frontend/dist/` and processed/artifact data are committed; raw dataset and `.env` are ignored | App runs immediately with Python deps only; that is why rebuilds must be committed |
| Phase 2 stack locked: Supabase (Auth + Postgres/RLS + Storage), Vercel Hobby, GitHub Actions ML worker | $0/month free tier; see PHASE_2_SPEC §11 D1-D4 |
| Audit events are best-effort and never break the request | PostgREST has no cross-request transaction; metadata only, no secrets or PII |

## 6. Known limitations and technical debt

- **Auth is verified against mocks/fakes only:** no real Supabase project has been connected yet;
  RLS policies have not been exercised against a live Postgres, and hosted workspace files still
  live on the API host's local disk (the Supabase Storage adapter from M1 is not wired into the
  workspace store yet). Treat hosted mode as staging-ready code, not a deployed service.
- **Frontend SDK not added:** the React app talks to our `/api/auth/*` proxy rather than the
  Supabase JS SDK, so there is no client-side token refresh flow yet; an expired token shows the
  sign-in screen again on the next request.
- **Missing account-management features:** invitations, member/role management, org rename/delete,
  ownership transfer, password reset and email-confirmation UX are not built (email confirmation
  only shows a "check your inbox" notice; `ensure_personal_org` on first login is the only org
  creation path).
- **Admin role has no unique powers yet** beyond `editor`: connectors, share links, AI config and
  invites (the admin-only features) belong to M4-M6.
- **Single retailer demo:** the bundled UCI dataset cannot answer for another store until a
  workspace is created and trained; module availability depends on mapped columns.
- **Associational models:** elasticity is not causal; targeting is not an uplift model; churn/CLV
  are estimates (see handbook §12).
- **No Docker/container assets or rate limiting/CSP yet** (M3/M7); `RP_AUTH_MODE=local` is not
  loopback-enforced by the app, so never expose it publicly.
- **Assistant support limits:** request body max 40 messages, backend trims history to 16 messages /
  16k chars; provider timeout 75 s; local-mode status still exposes `config_path`, provider and model
  (hosted modes redact to `configured` + `reason`). Assistant endpoints are not in `smoke_test.py`.
- **Large committed build:** JS bundle ~899 KB (243 KB gzip) triggers Vite's default warning
  threshold (raised to 1200 KB in config); consider code-splitting later.
- **No automated frontend tests yet** (Vitest/RTL or Playwright); UI role gating was verified by
  browser QA.
- **Environment drift in docs:** local `.venv` is Python 3.11.0 while `requirements.txt` header
  says tested on 3.12; CI uses the workflow's pinned version - keep them in sync when CI changes.
- **Reserved empty folders:** `models/`, `reports/figures/` exist but are unused.

## 7. Open questions for the next milestones

1. **M3 worker/queue:** Postgres-backed job table + GitHub Actions dispatch (free) vs a long-running
   container worker; how workspace artifacts move from local disk to Supabase Storage on Vercel's
   ephemeral filesystem.
2. **Account management scope:** whether invites/member management/org settings ship as a small M2b
   before M3, and which roles can grant `owner`.
3. **Share links (D6):** default expiry length, passcode requirement, whether any customer-level CSV
   may ever be shared.
4. **Connectors (D5):** confirm S3/GCS CSV + Shopify first; credentials encryption key management.
5. **Rate limits & abuse:** which limits (login, signup, uploads, AI chat, PDF generation) are
   required before any public launch.

## 8. How to re-check status

```powershell
# from project root
git status --short
git log --oneline -6
.\.venv\Scripts\python.exe -X utf8 -m pytest backend/tests -q -p no:cacheprovider -W ignore   # 125 tests
cd frontend; npm run build; cd ..                                                              # rebuilds dist/
# local mode (default) - start backend then:
.\.venv\Scripts\python.exe backend\smoke_test.py                                               # 24 checks on :8000
Invoke-RestMethod http://127.0.0.1:8000/api/health | ConvertTo-Json -Depth 4
Invoke-RestMethod http://127.0.0.1:8000/api/auth/me | ConvertTo-Json -Depth 4                   # local-owner identity
Invoke-RestMethod http://127.0.0.1:8000/api/orgs | ConvertTo-Json -Depth 4                      # local org
```

For hosted-mode local testing set `RP_AUTH_MODE=supabase` (or `required`), `SUPABASE_URL`,
`SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY` (plus `RP_INSECURE_COOKIES=1` only when testing over
plain HTTP on localhost) before starting uvicorn. For build, browser QA, troubleshooting, deployment
and rollback procedures see [RUNBOOK.md](RUNBOOK.md).

## 9. Update rule

Update this file whenever something ships, a decision is made, verification fails/passes on a new
commit, or roadmap scope changes. Keep the top table's date and baseline commit current; never
record secrets, keys or private dataset contents here.
