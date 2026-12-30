# RetailPulse - Status, Decisions & Roadmap

> Point-in-time snapshot. Re-verify with the commands in [RUNBOOK.md](RUNBOOK.md) before relying
> on it on another machine.

| | |
| --- | --- |
| **Last updated** | 2026-12-30 |
| **Code baseline** | `main` at `805e80a` (Vercel `requirements.txt` + `fastparquet` slimming + `/tmp` cache + DB workspace-before-job registration order) |
| **Current release** | RetailPulse v1.2 - local multi-workspace analytics + Phase 2 M1-M3 hosted auth, organisations, account management, RBAC and durable hosted storage/jobs |
| **Next approved work** | Resolve remaining `503` on hosted workspace creation (`Fetch/XHR` response / Vercel logs), verify `RP_GITHUB_TOKEN` (`Actions: Read and write`) + `RP_WORKER_CALLBACK_URL` (`https://retailpulse-team.vercel.app/api/internal/jobs/callback`) + Supabase Auth redirect URLs, run live worker dispatch + hosted browser QA, then Phase 2 M4-M7 |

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

**Phase 2 M3 - Hosted durability & account recovery** is now implemented on top of M2 (still
`RP_AUTH_MODE=local` / `RP_STORAGE_MODE=local` / `RP_JOB_MODE=local` by default):

- **Supabase Storage mirror (`backend/app/hosted.py`, `storage.py`, `workspaces.py`, `uploads.py`).**
  With `RP_STORAGE_MODE=supabase` the local `data/workspaces/` directory becomes a working cache and
  Supabase Storage is the durable source of truth: `workspaces/<id>/…` (source, versions, jobs,
  `workspace.json`) in the artifacts bucket and `staging/<upload_id>/…` in the uploads bucket.
  `workspace.json`/`meta.json` are uploaded last so readers never see a newer timestamp before its
  artifacts. `load_workspace` lazily hydrates when the remote manifest/state/version differs or an
  active version directory is missing; `list_workspaces` unions local directories with remote
  workspace prefixes; staged uploads hydrate on demand, publish on save/preview/create, and their
  remote objects are deleted on expiry/delete; workspace deletion removes remote objects.
- **Durable jobs + GitHub Actions worker (`backend/app/jobs.py`, `db.py`, migration
  `supabase/migrations/0002_hosted_jobs.sql`, `backend/worker/run_remote_job.py`,
  `.github/workflows/train-workspace.yml`).** With `RP_JOB_MODE=github` (aliases `durable`,
  `postgres`) `public.jobs` is the queue/source of truth and `public.workspace_versions` tracks
  published versions; creating a job publishes the bundle to Storage and dispatches the workflow via
  `workflow_dispatch` (stdlib HTTP; `RP_GITHUB_TOKEN`/`GITHUB_TOKEN`, `RP_GITHUB_REPOSITORY`,
  `RP_GITHUB_REF`, `RP_GITHUB_WORKFLOW`). The worker checks out the repo, downloads the workspace
  bundle to a temp dir, runs the Phase 1 pipeline while mirroring stage/progress to Postgres and
  polling for cancellation, then publishes the new immutable version + `workspace.json` back to
  Storage (pruning deleted versions) and updates the job/version/workspace rows. On failure the
  previous active version is kept and the job/workspace are marked failed with the error stage. The
  API exposes `POST …/jobs/{id}/cancel` (idempotent; restores the workspace to its previous ready
  state or `failed`), `POST …/jobs/{id}/retry` (only failed/cancelled; creates a fresh job) and
  `POST /api/internal/jobs/callback` (shared-secret `X-RP-Worker-Token` for `RP_WORKER_SECRET`).
  Startup and periodic recovery fail stale `queued/running/cancelling` jobs after
  `RP_JOB_STALE_MINUTES` (default 45). The frontend JobProgress component now shows Cancel while
  active and Retry (via the retry endpoint) when failed/cancelled, and terminal polling includes
  `cancelled`.
- **Account recovery & session refresh (`backend/app/auth.py`, `main.py`, frontend `auth.tsx`,
  `AuthScreen.tsx`, `components/ResetPasswordScreen.tsx`, `api.ts`).** Hosted modes now set an
  additional `HttpOnly` `sb-refresh-token` cookie. New endpoints: `POST /api/auth/refresh`,
  `POST /api/auth/forgot-password` (Supabase `/auth/v1/recover`, generic message),
  `POST /api/auth/resend-confirmation` (`/auth/v1/resend`), `POST /api/auth/reset-password`
  (accepts recovery `access_token`+`refresh_token`, PKCE `code`, or `token_hash`+`type`; updates the
  password via `PUT /auth/v1/user` and starts a session). `GET /api/auth/me` silently refreshes with
  the refresh cookie when the access cookie expired. The frontend retries once after a `401` on
  non-auth API calls via `/api/auth/refresh` (single-flight), exposes Forgot password / Resend
  confirmation links on the sign-in screen, and renders `/reset-password` (hash or query recovery
  parameters) with a new-password form that strips tokens from the address bar.
- **Ops hardening (`backend/app/main.py`, `vercel.json`).** `/api/healthz` (liveness) and
  `/api/readyz` (auth config, DB when needed, storage, durable dispatch; `503` when unhealthy);
  CSP + security headers on every response (`no-store` on `/api/`); unsafe cookie-authenticated
  requests with a cross-origin `Origin` header are rejected `403` (absent `Origin` allowed for
  scripts/tests); DB/storage failures return `503` JSON. `vercel.json` mirrors the headers for static
  assets.
- **Not built in M3:** `Dockerfile` / `docker-compose.yml` / `.dockerignore` (no Docker CLI on the
  dev machine and the locked stack uses Vercel + Supabase + GitHub Actions), live
  Supabase/Vercel provisioning and a real worker dispatch drill. (Invitations/member management, org
  settings/ownership transfer shipped in the following account-management commit.)

Verified locally: `backend/tests/test_phase2_m3.py` (14 tests against the same in-memory fake
Supabase extended with Storage + jobs/versions tables) plus the existing 125 tests = **139 passed**;
frontend `tsc -b && vite build` succeeds; local-mode smoke test **24/24**. Hosted-mode flows have
not been run against a live Supabase project or GitHub Actions worker yet.

**Phase 2 M2 account management (this commit - org settings, members, invitations, ownership
transfer)** is now implemented on top of M2 auth/RBAC while keeping `local` mode the default:

- **Organisation management (`backend/app/db.py`, `main.py`).** `POST /api/orgs` creates an
  organisation (creator becomes `owner`, unique slug `name-<hex>`); `PATCH /api/orgs/{org_id}`
  renames/updates `name`/`slug`/`branding_json` (admin+). `GET /api/orgs/{org_id}/members` lists
  members with emails resolved through the Supabase Admin API (best effort) plus `my_role`.
  `PATCH /api/orgs/{org_id}/members/{user_id}` changes a role (`viewer|editor|admin` only; assigning
  `owner` returns `422`); `DELETE` removes a member. Rules: self role change/removal -> `400`; admins
  act only on non-owners (owner targets -> `403`); editors/viewers -> `403`; non-members / unknown
  orgs -> `404` (`Organisation not found.`); anonymous -> `401`; `local` mode -> `403`; DB outage ->
  `503`.
- **Ownership transfer.** `POST /api/orgs/{org_id}/transfer-ownership` is owner-only; the target
  must be a member, not the caller and not already owner (`400`). The target is promoted to `owner`
  and the caller demoted to `admin`; the DB helper rolls the promotion back if the demotion fails.
- **Invitations.** `GET/POST/DELETE /api/orgs/{org_id}/invites[/{invite_id}]` (admin+) create,
  list and revoke pending invites; `POST` returns the one-time accept path (`/invite/<token>`).
  Tokens are `secrets.token_urlsafe(32)`, only the SHA-256 hash is stored, TTL is 7 days, and
  **no invitation email is sent** - the inviter copies and shares the link. `GET
  /api/invites/{token}` previews an invite; `POST /api/invites/accept` requires a signed-in user
  whose email matches the invite (`403` on mismatch), is single-use (replay `404`, expired `410`,
  tampered `404`) and creates the membership with `invited_by` + `accepted_at`. An existing member
  accepting keeps their current role and gets `already_member: true`. Invite tokens are hashed and
  never stored in plain text; audit events are written for every org/member/invite/transfer action
  (`org.create`, `org.update`, `member.role_update`, `member.remove`, `ownership.transfer`,
  `invite.create`, `invite.revoke`, `invite.accept`).
- **Frontend (`OrgSettingsModal.tsx`, `CreateOrgModal.tsx`, `InviteScreen.tsx`, `AccountMenu.tsx`,
  `App.tsx`, `styles.css`).** The account menu lists each organisation with a Manage button and a
  "+" button to create a new one; organisation settings shows rename, members with role selects and
  remove/transfer confirmations, and invitations with a copyable single-use link. `/invite/<token>`
  renders a standalone invitation card (organisation, invited email, role, expiry, Accept) after
  sign-in; accepting refreshes the org list and remounts the workspace provider so newly joined
  workspaces appear immediately. Viewers see a read-only member list. `local` mode renders no
  account UI and changes nothing.

Verified locally: new `backend/tests/test_phase2_accounts.py` (15 tests) plus all existing tests =
**154 passed**; frontend `tsc -b && vite build` succeeds; browser QA against a local fake Supabase
stack covered rename, role change, invite create/copy-link, invite revoke, invite accept via
`/invite/<token>`, member removal, ownership transfer to an admin and transfer back, and viewer
read-only view. Live Supabase provisioning/RLS and hosted browser QA remain blocked on credentials.

## 2. Verified health snapshot (2026-12-30)

| Check | Result |
| --- | --- |
| Frontend production build (`npm run build`: `tsc -b && vite build`) | **Pass** - `dist/index.html` (0.91 kB), `assets/index-BOLjnMsF.css` (105.77 kB), `assets/index-DGPIlkIU.js` (930.97 kB) |
| Backend automated suite (`pytest backend/tests -q`) | **154 passed, 0 failed** (79 Phase 1 + 6 M1 + 40 M2 + 14 M3 + 15 account-management tests; upstream Starlette `TestClient` deprecation notice only) |
| API smoke test (`backend/smoke_test.py`) | **24 PASS / 0 FAIL** against fresh uvicorn in `local` mode (`demo` parity unchanged); wired into `.github/workflows/ci.yml` |
| `GET /api/health` (local) | `status: "ok"`, all five demo artifacts `true` |
| `GET /api/healthz` / `GET /api/readyz` (local) | `200`: `status: "ok"`, jobs/storage checks ok, `mode: "local"` (database check only runs when hosted auth or durable jobs are enabled) |
| `GET /api/auth/me` (local) | `{"mode":"local","authenticated":true,"user":{"id":"local-owner","email":"local@retailpulse.invalid","role":"owner","is_local":true}}` |
| `GET /api/orgs` (local) | `{"items":[{"id":"local","name":"Local Workspace","slug":"local","role":"owner"}]}` |
| M3 hosted flows (fake Supabase, pytest) | Storage publish/hydrate/delete + staging roundtrip, durable run/dispatch/cancel/retry, dispatch failure, stale recovery, callback auth, remote worker success/failure/cancel-skip, forgot/reset/resend/refresh/logout, health/ready + 503, CSP/headers, Origin CSRF, docs hidden - all pass |
| Browser QA - local mode | `1440x1000` and `390x844`: zero horizontal overflow, zero console errors, topbar tabs fit, no account UI, switcher copy still "saved on this machine" |
| Browser QA - hosted mode (fake Supabase) | `1440x1000` and `390x844`: auth screen, wrong-password error, sign-up -> personal org, demo preview banner, viewer / editor / admin / owner gating, account menu, owner deletion -> fallback to demo, hosted sample workspace creation + registration, zero overflow / console errors (M2 QA; M3 auth-recovery UI verified by build + local route check, not yet re-run through full hosted browser QA) |
| Account-management flows (fake Supabase, pytest + browser QA) | Org rename, role change + revert, invite create/copy-link, invite revoke, invite accept via `/invite/<token>` (invitee's org list + workspace list update immediately), member removal, ownership transfer to admin and back, new-organisation creation, viewer read-only settings view (no role selects / remove / transfer / invite form) - all pass |
| Git working tree | M3 commit (`756dbf9`) plus account-management changes on `main` (backend + tests + frontend source + rebuilt `dist` + docs); `data/workspaces/` and `.env` untouched / ignored |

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
- [x] **Phase 2 M2 account-management UI:** organisation settings modal (rename, member list with
      role selects, remove/transfer confirmations, pending invitations, create invite with copyable
      single-use link, revoke), create-organisation modal, `/invite/<token>` invitation landing
      screen (preview, accept, already-member note, error states), account-menu Manage / "New
      organisation" actions, viewer read-only settings view.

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

### Phase 2 - M3 hosted durability, account recovery & ops hardening (this commit)

- [x] `backend/app/hosted.py`: workspace + staging mirror between local cache and Supabase Storage
      (`workspaces/<id>/…` artifact bucket, `staging/<upload_id>/…` uploads bucket; meta published
      last; deletion sweeps remote prefixes; `storage_ready` for `/api/readyz`).
- [x] `backend/app/storage.py`: `list_keys` on the storage protocol (local + recursive Supabase
      Storage list API).
- [x] `backend/app/workspaces.py` / `uploads.py`: lazy hydration on load/list, publish on save /
      sheet change / create, remote staging cleanup on expiry/delete, remote object deletion on
      workspace delete. Dual package/top-level imports preserved.
- [x] `backend/app/db.py`: PostgREST helpers for jobs (`create/get/list/update`, state+updated
      queries), workspaces (`update_workspace_row`), versions (`upsert_workspace_version`) and
      `check_db_ready`.
- [x] `backend/app/jobs.py`: durable `RP_JOB_MODE=github|durable|postgres` backend, GitHub
      `workflow_dispatch` via stdlib HTTP, `enqueue_job`, cancel, retry, worker callback, stale job
      recovery, startup recovery, publish-before-dispatch ordering, dispatch-failure fallback.
- [x] `supabase/migrations/0002_hosted_jobs.sql`: additive job columns (`error_stage`,
      `result_json`, `updated_at`), one-active-job partial unique index, state/updated index,
      updated_at triggers, select grants.
- [x] `backend/worker/run_remote_job.py` + `.github/workflows/train-workspace.yml`: checkout +
      Python 3.12 + full ML deps, download bundle, run pipeline with DB progress + cancellation
      polling, publish version + `workspace.json`, prune deleted versions, update Postgres rows,
      preserve previous active version on failure, optional shared-secret callback.
- [x] `backend/app/auth.py` + `main.py`: refresh cookie + `refresh_supabase_session`,
      `/api/auth/refresh`, `/api/auth/forgot-password`, `/api/auth/resend-confirmation`,
      `/api/auth/reset-password` (`access_token`/PKCE `code`/`token_hash`), silent refresh in
      `/api/auth/me`, both cookies cleared on logout, Origin check for unsafe requests, CSP/security
      headers, `/api/healthz`, `/api/readyz`, DB/storage 503 handlers, job cancel/retry/callback
      routes, remote object delete.
- [x] Frontend: `api.ts` single-flight 401 refresh + retry (auth endpoints excluded), `auth.tsx`
      `forgotPassword`/`resendConfirmation`/`resetPassword`, `AuthScreen.tsx` forgot-password view +
      resend-confirmation link, new `ResetPasswordScreen.tsx` wired at `/reset-password` in
      `App.tsx`, `JobProgress.tsx` cancel/retry via job endpoints + cancelled state, `Layout.tsx` /
      `UploadWizard.tsx` refresh hooks, `workspace.tsx` / `api.ts` terminal `cancelled`, `types.ts`
      job states, CSS additions, rebuilt `frontend/dist`.
- [x] `backend/tests/test_phase2_m3.py`: 14 tests for storage mirror, durable jobs, remote worker,
      auth recovery/refresh, health probes, headers, CSRF and docs hiding; extended `FakeSupabase`
      from M2 with Storage, jobs/versions tables and recovery flows.
- [x] `.env.example`, `vercel.json` headers, and docs updated for M3.
- [ ] Docker/container assets (`Dockerfile`, `docker-compose.yml`, `.dockerignore`) - not built (no
      Docker CLI locally; locked stack uses Vercel + Supabase + GitHub Actions).
- [ ] Live Supabase/Vercel provisioning, real worker dispatch and hosted browser QA - blocked on
      credentials/CLIs.

### Phase 2 - M2 account management (this commit)

- [x] `backend/app/db.py`: `get_org`, `get_membership`, `get_user_email` (Supabase Admin API, best
      effort), `list_org_members`, `add_membership`, `update_membership_role`, `remove_membership`,
      `create_org` (rolls back the org when the owner membership insert fails), `update_org`,
      `transfer_ownership` (rolls back promotion if demotion fails), `create_invitation`,
      `list_pending_invitations`, `get_invitation[_by_token_hash]`, `mark_invitation_accepted`,
      `delete_invitation`.
- [x] `backend/app/main.py`: `POST /api/orgs`, `PATCH /api/orgs/{org_id}`, `GET
      /api/orgs/{org_id}/members`, `PATCH|DELETE /api/orgs/{org_id}/members/{user_id}`, `POST
      /api/orgs/{org_id}/transfer-ownership`, `GET|POST|DELETE /api/orgs/{org_id}/invites[/{invite_id}]`,
      `GET /api/invites/{token}`, `POST /api/invites/accept`; request models, role/ownership/self
      guards, SHA-256 invite token hashing, ISO-8601 UTC timestamp parsing (`_parse_ts`), audit
      events.
- [x] Frontend: `components/OrgSettingsModal.tsx`, `components/CreateOrgModal.tsx`,
      `components/InviteScreen.tsx`, `AccountMenu.tsx` Manage/"+" actions + modal mounting,
      `App.tsx` `/invite/:token` route, `auth.tsx` `bumpEpoch` (remounts `WorkspaceProvider` after
      joining an org), `api.ts` workspace-independent `/api/invites`, `types.ts` org member/invite
      types, `styles.css` org-settings/invite styles, rebuilt `frontend/dist`.
- [x] `backend/tests/test_phase2_accounts.py`: 15 tests covering local-mode 403, anonymous 401,
      Origin CSRF check, create/rename org, member listing, role hierarchy, member removal, invite
      create/list/revoke/preview/accept/expired/tampered/existing-member, ownership transfer +
      rollback on demotion failure, DB outage 503; `FakeSupabase` in `test_phase2_m2.py` extended
      with the `invitations` table and `/auth/v1/admin/users/{id}`.
- [x] Browser QA against a local fake Supabase stack for all account-management flows (desktop).
- [ ] Real hosted-mode browser QA / live RLS check - blocked on Supabase/Vercel credentials.

### Documentation and QA

- [x] README model results, limitations and setup.
- [x] Browser QA across desktop + mobile viewports, zero console errors, screenshots `01`-`18`.
- [x] Documentation hub + handbook + status + runbook + Phase 1 spec + Phase 2 spec updated; Phase 2
      §3 security modes/lifecycle, §4 enforcement note, §7 API status, §8 checklist, §9 matrix tests,
      §10 milestones and §12 definition-of-done status reflect M1-M3.
- [x] GitHub Actions CI workflow (`.github/workflows/ci.yml`: frontend build + backend `pytest` + API smoke test).
- [ ] Automated frontend tests, container image, live Supabase/Vercel staging deployment - not started.
- [ ] Hosted-mode screenshots in `docs/screenshots/` - not added yet (QA captures were local temp files).

## 4. What is in progress / not done

| Item | State |
| --- | --- |
| Phase 2 M1 - schema/RLS, storage adapter, Vercel config, ML worker | **Done** (`fa3eda7`) |
| Phase 2 M2 - auth, orgs & RBAC, role-gated frontend | **Done** (`125/125` pytest, browser QA local + fake Supabase) |
| Phase 2 M3 - hosted durable storage/jobs, auth recovery/refresh, health probes, headers, cancel/retry UI | **Hosted durability done** (`139/139` pytest, `24/24` smoke, `npm run build`); containers NOT built |
| Phase 2 M3 remainder - `Dockerfile` + `docker-compose.yml` + `.dockerignore` | Not built (no Docker CLI locally; not required by the locked Vercel/Supabase/GitHub Actions stack) |
| Phase 2 M4 - share links & white-label PDF | Not started |
| Phase 2 M5 - connectors (S3 CSV + Shopify) | Not started |
| Phase 2 M6 - workspace AI keys, budgets & streaming | Not started |
| Phase 2 M7 - hardening, rate limits, E2E, release | Not started (CSP/basic security headers shipped early in M3; rate limits, Playwright E2E, live backup/restore drills, release tag remain) |
| Account management - org create/rename, members, invitations, ownership transfer | **Done** (`154/154` pytest, fake-Supabase browser QA); org deletion not built; invite emails not sent (link is shared manually); live hosted QA blocked on credentials |
| Real Supabase project + Vercel deployment + live worker dispatch | **In progress** - Supabase migrations `0001`+`0002` applied, Auth/tables/buckets + GitHub workflow verified; Vercel live at `https://retailpulse-team.vercel.app` (`/api/healthz` `200`, `/api/readyz` `200` with `auth: required`, `jobs: github`, `storage: supabase`, `database: ok`). Fixed `[PYTHON_REQUIREMENTS_PARSE_ERROR]` (`55cc1be`), `[LAMBDA_SIZE_EXCEEDED]` 665 MB -> `<500 MB` via `fastparquet` (`dab2b2b`), and `jobs.workspace_id` FK violation (`805e80a`). **Open errors:** earlier upload job `job_60b1fa24f3e4` failed `workflow_dispatch` (`RP_GITHUB_TOKEN` needs `Actions: Read and write`); hosted workspace creation still reporting `503` in browser (awaiting `Fetch/XHR` response / Vercel logs) |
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
| `viewer < editor < admin < owner`; uploads/samples/workspace creation need `editor`+ anywhere | Simple, testable ladder; `owner` alone can delete workspaces and transfer ownership; admins manage non-owner members, invites and org settings |
| `PATCH` member role accepts only `viewer|editor|admin`; `owner` moves only via `POST /transfer-ownership` | One explicit, reversible-only-by-new-owner path for ownership; assigning `owner` via PATCH returns `422`; self role change/removal returns `400` |
| Invitations store only a SHA-256 token hash, expire after 7 days, are single-use, and send no email | Safe token handling with zero email infrastructure; the inviter copies the `/invite/<token>` link; accepting requires being signed in as the invited email; existing members keep their current role (`already_member: true`) |
| Members' emails are resolved best-effort via the Supabase Admin API | PostgREST cannot read `auth.users`; failure falls back to a short member id and only weakens duplicate-member detection on invite creation |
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

- **Hosted durability is verified against mocks/fakes only:** no real Supabase project has been
  connected yet; migrations/RLS have not been exercised against live Postgres, Supabase Storage
  buckets/RLS have not been provisioned, and GitHub Actions `workflow_dispatch` + worker callback
  have not been run against the real repository. Storage hydration/publish, durable jobs, recovery
  and the remote worker were tested with in-memory fake Supabase only. Treat hosted mode as
  staging-ready code, not a deployed service.
- **Live provisioning steps still required:** apply `0001_phase2_schema.sql` and
  `0002_hosted_jobs.sql`, create the `retailpulse-artifacts`/`retailpulse-uploads` Storage buckets,
  configure Supabase Auth redirect URLs (reset password -> `/reset-password`) and SMTP/email
  templates, set Vercel env vars (`RP_AUTH_MODE=required`/`supabase`, `RP_STORAGE_MODE=supabase`,
  `RP_JOB_MODE=github`, Supabase keys, `RP_GITHUB_TOKEN`, `RP_GITHUB_REPOSITORY`,
  `RP_WORKER_SECRET`, optional `RP_WORKER_CALLBACK_URL`), and add the same secrets/vars to GitHub
  Actions. None of this can be verified without Supabase/Vercel/GitHub credentials and CLIs.
- **Reset/confirmation emails depend on Supabase Auth config:** the app calls Supabase
  `/auth/v1/recover` and `/auth/v1/resend`; actual delivery requires SMTP configured in Supabase, and
  the reset link must redirect to `<app-origin>/reset-password` (the confirmation email link should
  redirect to the app origin). The frontend handles hash (`access_token`) and query (`code`,
  `token_hash`) recovery parameters, but live email links are untested.
- **Account-management limits:** organisation deletion/archiving is not built (create/rename only),
  invitations send no email (share the `/invite/<token>` link manually), and accepting an invitation
  requires being signed in with the invited email address (users must sign up/sign in first; the
  `/invite/<token>` route is preserved through sign-in). Member emails rely on the Supabase Admin
  API and fall back to an opaque member id when unavailable. Everything account-management is
  verified against fake Supabase only; live RLS policies for the new writes have not been exercised
  on a real project. Admin now has real powers (rename org, invite/remove non-owner members, change
  non-owner roles) in addition to `editor`.
- **Single retailer demo:** the bundled UCI dataset cannot answer for another store until a
  workspace is created and trained; module availability depends on mapped columns.
- **Associational models:** elasticity is not causal; targeting is not an uplift model; churn/CLV
  are estimates (see handbook §12).
- **No Docker/container assets and no rate limiting yet** (M3 remainder / M7); `RP_AUTH_MODE=local`
  is not loopback-enforced by the app, so never expose it publicly. HSTS is expected from the
  hosting proxy; CSRF protection is an Origin-header check plus `SameSite=Lax` (no per-session token
  yet).
- **Assistant support limits:** request body max 40 messages, backend trims history to 16 messages /
  16k chars; provider timeout 75 s; local-mode status still exposes `config_path`, provider and model
  (hosted modes redact to `configured` + `reason`). Assistant endpoints are not in `smoke_test.py`.
- **Large committed build:** JS bundle ~931 KB (251 KB gzip) triggers Vite's default warning
  threshold (raised to 1200 KB in config); consider code-splitting later.
- **No automated frontend tests yet** (Vitest/RTL or Playwright); UI role gating was verified by
  browser QA.
- **Environment drift in docs:** local `.venv` is Python 3.11.0 while `requirements.txt` header
  says tested on 3.12; CI uses the workflow's pinned version - keep them in sync when CI changes.
- **Reserved empty folders:** `models/`, `reports/figures/` exist but are unused.

## 7. Open questions for the next milestones

1. **Live deployment credentials:** who provisions the Supabase project (apply `0001` + `0002`,
   buckets, Auth redirect/SMTP), Vercel project/env vars, and GitHub Actions secrets (`SUPABASE_URL`,
   `SUPABASE_SERVICE_ROLE_KEY`, `RP_WORKER_SECRET`, callback URL)? Required before any hosted-mode
   browser QA or real worker drill.
2. **Containers:** the locked stack (D1–D4) is Vercel + Supabase + GitHub Actions; decide whether
   `Dockerfile`/`docker-compose.yml` are still wanted for local/self-host parity or can be dropped
   from M3 since no Docker CLI is available here.
3. **Organisation lifecycle:** should owners be able to delete/archive an organisation (and what
   happens to its workspaces), and are invite emails wanted once SMTP is configured?
4. **Share links (D6):** default expiry length, passcode requirement, whether any customer-level CSV
   may ever be shared.
5. **Connectors (D5):** confirm S3/GCS CSV + Shopify first; credentials encryption key management.
6. **Rate limits & abuse:** which limits (login, signup, password reset, uploads, AI chat, PDF
   generation) are required before any public launch (M7).

## 8. How to re-check status

```powershell
# from project root
git status --short
git log --oneline -6
.\.venv\Scripts\python.exe -X utf8 -m pytest backend/tests -q -p no:cacheprovider -W ignore   # 154 tests
cd frontend; npm run build; cd ..                                                              # rebuilds dist/
# local mode (default) - start backend then:
.\.venv\Scripts\python.exe backend\smoke_test.py                                               # 24 checks on :8000
Invoke-RestMethod http://127.0.0.1:8000/api/health | ConvertTo-Json -Depth 4
Invoke-RestMethod http://127.0.0.1:8000/api/healthz | ConvertTo-Json -Depth 4                 # liveness
Invoke-RestMethod http://127.0.0.1:8000/api/readyz | ConvertTo-Json -Depth 5                  # readiness
Invoke-RestMethod http://127.0.0.1:8000/api/auth/me | ConvertTo-Json -Depth 4                   # local-owner identity
Invoke-RestMethod http://127.0.0.1:8000/api/orgs | ConvertTo-Json -Depth 4                      # local org
```

For hosted-mode local testing set `RP_AUTH_MODE=supabase` (or `required`) with `SUPABASE_URL`,
`SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`; add `RP_STORAGE_MODE=supabase` for Storage
hydration/publish and `RP_JOB_MODE=github` + `RP_GITHUB_TOKEN` + `RP_GITHUB_REPOSITORY` for durable
jobs (plus `RP_INSECURE_COOKIES=1` only when testing over plain HTTP on localhost). For build,
browser QA, troubleshooting, deployment and rollback procedures see [RUNBOOK.md](RUNBOOK.md).

## 9. Update rule

Update this file whenever something ships, a decision is made, verification fails/passes on a new
commit, or roadmap scope changes. Keep the top table's date and baseline commit current; never
record secrets, keys or private dataset contents here.
