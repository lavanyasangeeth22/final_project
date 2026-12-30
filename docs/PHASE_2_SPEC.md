# Phase 2 Specification — Accounts, Collaboration, Connectors & Public Hosting

> **Status: M1 DONE · M2 DONE including account management (org create/rename, members, invitations,
> ownership transfer) · M3 DONE for hosted durability (Supabase Storage mirror, durable GitHub Actions
> job queue/worker, auth recovery/refresh, health probes & security headers) — container assets
> (Dockerfile/compose) are NOT built; M4–M7 remain.**
> RetailPulse Phase 1 (`0d6e7d5`, polished at `b53af2d`, CI added) ships local-only multi-workspace
> analytics. Phase 2 targets a **$0/month free-tier stack** using **Vercel Hobby** (React SPA + slim
> Python FastAPI API), **Supabase Free** (Auth + Postgres + Storage), and **GitHub Actions** (heavy
> ML training jobs). M1 delivered the schema/RLS migration, storage adapter, Vercel config and ML
> worker workflow; M2 adds server-side RBAC, auth/org endpoints, the sign-in/account UI and the
> mocked-Supabase auth & RBAC test matrix. M2 account management adds organisation create/rename,
> member listing with role changes/removal, hashed single-use invitations (`/invite/<token>`,
> 7-day expiry, no automatic email) and owner-only ownership transfer, plus the organisation
> settings / create-organisation / invitation UI. M3 wires Supabase Storage into the workspace store,
> moves jobs to Postgres + `workflow_dispatch` with a remote worker (`backend/worker/run_remote_job.py`),
> adds password reset / email confirmation / refresh-token flows, `/api/healthz` + `/api/readyz`,
> security headers/CSP and Origin checks. Everything is still verified against mocked/fake Supabase
> and local runs only — no live Supabase/Vercel project has been provisioned yet.

| | |
| --- | --- |
| **Last updated** | 2026-12-30 |
| **Code baseline** | `main` at `756dbf9` (Phase 2 M3) + Phase 2 M2 account management |
| **Hosting target** | **$0/month free stack:** Vercel Hobby + Supabase Free + GitHub Actions |
| **Depends on** | [Phase 1 Spec](PHASE_1_SPEC.md) · [Handbook](PROJECT_HANDBOOK.md) · [Runbook](RUNBOOK.md) · [Status](STATUS.md) |
| **Primary outcome** | RetailPulse becomes safe to host online for free for multiple users/teams: Supabase Auth + Postgres RLS, read-only share links, white-label PDF reports, scheduled data connectors, workspace-level AI config/streaming, durable free-tier ML jobs, and production deployment hardening — while preserving local single-user dev mode and the read-only `demo` workspace |

---

## 1. Why Phase 2 exists

Phase 1 proved that RetailPulse can analyse arbitrary retail order exports in isolated local
workspaces. Two gaps block real team, consultant, and client use:

1. **Trust & access boundary:** workspace IDs in Phase 1 are partition keys, not authorization.
   There is no login, no role separation, open CORS, open `/docs`, and unauthenticated access to
   every workspace, upload, export, and `/api/assistant/status`. It cannot safely be exposed online
   with private retailer data.
2. **Ongoing operations:** data still arrives by manual upload, training runs in an in-process
   subprocess on local disk (lost on restart), reports carry RetailPulse branding only, and Pulse AI
   uses one global `.env` key with buffered replies.

**Success statement:** an agency, retailer, or analyst team can deploy RetailPulse on HTTPS, sign
in, invite teammates/clients with least-privilege roles (`owner` / `admin` / `editor` / `viewer`),
connect a store or bucket for scheduled refreshes, share a revocable read-only snapshot link, export
a branded PDF report, and query a workspace-scoped streaming AI assistant — with strict tenant
isolation proven by automated tests.

**Guiding principles**

1. **Fail closed on auth & isolation:** every private route checks authenticated identity *and*
   workspace membership before touching storage, cache, or AI context. Missing/invalid auth returns
   `401`; unauthorized workspace access returns `404` or `403` consistently without leaking existence.
2. **Keep local/demo frictionless:** a documented `RP_AUTH_MODE=local` (dev-only, bound to
   `127.0.0.1`) preserves quick demos and CI smoke tests, while `RP_AUTH_MODE=required` is mandatory
   for any non-loopback deployment (startup refuses unsafe config unless explicitly overridden).
3. **Reuse Phase 1 analytics & contracts:** the pipeline, artifacts, module manifest, simulators,
   and frontend pages stay intact; Phase 2 wraps them with identity, metadata DB, object storage,
   and a durable job queue.
4. **Least-privilege secrets:** connector tokens, SMTP keys, and workspace AI keys are encrypted at
   rest and never returned in API responses, logs, exports, or AI prompts.
5. **No silent public exposure:** share links are opt-in, scoped to one pinned workspace version,
   revocable, expirable, and read-only (no uploads, no raw customer PII downloads, no AI chat by
   default unless explicitly enabled).

---

## 2. Scope

### 2.1 In scope

| ID | Capability |
| --- | --- |
| P2-01 | **Accounts & Auth:** email + password (Argon2id) or OIDC/magic-link sign-in, session cookies (`HttpOnly`, `Secure`, `SameSite=Lax`), CSRF protection, password reset, logout, rate limiting |
| P2-02 | **Organisations & RBAC:** organisations/teams own workspaces; roles `owner`, `admin`, `editor`, `viewer`; invitations with expiring tokens; built-in `demo` remains globally readable & immutable |
| P2-03 | **Metadata DB & migrations:** PostgreSQL (SQLite allowed only for local dev/tests) via SQLAlchemy + Alembic replacing scattered `workspace.json` index lookups; artifacts stay in object/file storage |
| P2-04 | **Durable storage & backups:** storage adapter supporting local disk (dev) and S3-compatible object storage (prod) for normalized tables, versioned artifacts, exports, and branding assets; automated backup/restore playbook |
| P2-05 | **Durable background jobs:** persistent queue/worker (Redis/Celery/RQ/Arq or Postgres-backed worker — see D4) decoupled from the API process, supporting retries, timeouts, cancellation, concurrency caps, and restart resilience |
| P2-06 | **Read-only share links:** signed, opaque, revocable, optionally expiring & passcode-gated links pinned to a workspace or version; stripped of raw customer explorer PII by default |
| P2-07 | **White-label PDF reports:** workspace/org branding (display name, logo, accent color, footer text, optional "Powered by RetailPulse" toggle) applied to ReportLab PDF exports |
| P2-08 | **Data connectors & scheduled refresh:** pull-based order ingestion reusing Phase 1 normalization/mapping contract, starting with **S3/GCS CSV drop** + **Shopify** + **generic REST/webhook pull** (WooCommerce/Stripe/Amazon follow as adapters) + cron schedule & manual "Sync now" |
| P2-09 | **Workspace AI config & streaming:** optional per-workspace encrypted AI key/provider/budget cap (falling back to org/global or disabled), monthly usage/token ledger, and SSE token streaming in Pulse AI while keeping provider/model names hidden in the UI |
| P2-10 | **Public-hosting hardening:** strict CORS allow-list, security headers (CSP, HSTS, X-Content-Type-Options, Referrer-Policy), disabled/authenticated `/docs` in prod, structured audit logs, upload/API rate limits, non-root Dockerfile + Compose, health/readiness probes, secret management |
| P2-11 | **Security, isolation & E2E tests:** cross-tenant authz matrix tests, share-link revocation/expiry tests, connector idempotency tests, streaming AI abort/budget tests, frontend auth/invite tests, container smoke test in CI |

### 2.2 Out of scope (Phase 3 or later)

- Opt-in anonymised cross-retailer benchmarks / k-anonymity network layer.
- Marketing/inventory write-back integrations (pushing audiences to Klaviyo/Mailchimp/Meta or writing prices/POs back to stores).
- Public developer API / customer-facing webhook subscriptions with OAuth app marketplace.
- Automated model drift monitoring, scheduled hyperparameter re-selection, and multi-region HA.
- Native mobile apps, SSO/SAML enterprise directory sync (SCIM), and full Stripe subscription billing (usage ledger is included; payment processing is optional/deferred per D8).

---

## 3. Security boundary & deployment modes

M2 implementation uses Supabase Auth for credentials and sessions (no custom password hashes or
`RP_SESSION_SECRET` / `DATABASE_URL` are stored by the app); the backend verifies each access token
server-side and uses the service-role key only for PostgREST RBAC/audit lookups.

**M3 session lifecycle & hardening (hosted modes):** login/signup/refresh set an `HttpOnly`
`sb-access-token` cookie (short-lived) plus an `HttpOnly` `sb-refresh-token` cookie (`Path=/`); the
frontend replays an API request once after a `401` via `POST /api/auth/refresh` (single-flight), and
`GET /api/auth/me` also refreshes silently on page reload. `POST /api/auth/forgot-password` and
`POST /api/auth/resend-confirmation` always return generic messages (no account enumeration);
`POST /api/auth/reset-password` accepts Supabase recovery session tokens (`access_token` +
`refresh_token`), PKCE `code`, or `token_hash` + `type`, then updates the password with
`PUT /auth/v1/user`. Every response carries CSP (`default-src 'self'`, `frame-ancestors 'none'`,
`connect-src` = self + `RP_ALLOWED_ORIGINS`), `X-Content-Type-Options`, `X-Frame-Options: DENY`,
`Referrer-Policy`, `Permissions-Policy` and `Cache-Control: no-store` on `/api/`. Unsafe
cookie-authenticated requests (`POST`/`PUT`/`PATCH`/`DELETE`) with a cross-origin `Origin` header are
rejected with `403`; requests without an `Origin` header (server-to-server, tests) still pass.
`GET /api/healthz` returns liveness JSON; `GET /api/readyz` checks auth config, database (when
required), storage and durable job dispatch, returning `503` when a required dependency is down.

| Mode | Intended use | Auth | CORS / cookies | `/docs` & `/api/assistant/status` |
| --- | --- | --- | --- | --- |
| `RP_AUTH_MODE=local` (default) | Single-user local laptop, dev, CI smoke, demos | Disabled — every request is the synthetic local owner (`local-owner`); `/api/auth/*` return that identity without calling Supabase | Phase 1 behaviour: CORS `*`, no cookie needed. Intended for loopback only (not enforced by the app — never expose publicly) | Enabled locally; assistant status keeps local diagnostics |
| `RP_AUTH_MODE=supabase` | Hosted / staging / public deployments backed by Supabase | Mandatory on every private route. Access token read from `Authorization: Bearer …` or the `HttpOnly` `sb-access-token` cookie and verified via `GET {SUPABASE_URL}/auth/v1/user` (60 s in-process TTL cache, cleared on logout) | `RP_ALLOWED_ORIGINS` comma-separated allow-list; empty list = same-origin only. Credentials allowed only when the list is explicit (never with `*`). Login cookie: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` unless `RP_INSECURE_COOKIES=1` (local HTTPS tunneling only) | `/docs`, `/redoc`, `/openapi.json`, `/docs/oauth2-redirect` return **404**; assistant status returns only `configured` + `reason` (no provider, model, or config paths) |
| `RP_AUTH_MODE=required` | Alias of `supabase` for shared / hosted deployments | Identical request behaviour to `supabase` | Identical to `supabase` | Identical to `supabase` |

**Startup fail-fast (`validate_auth_config`):** `supabase` refuses to start unless `SUPABASE_URL`
and `SUPABASE_ANON_KEY` are set; `required` additionally requires `SUPABASE_SERVICE_ROLE_KEY` (used
for PostgREST RBAC + audit writes); any other value raises `RuntimeError`. `local` needs no
Supabase variables.

**Authorisation outcomes (hosted modes, private workspaces):**

| Situation | Response |
| --- | --- |
| Missing or invalid/expired token | `401` (`Sign in required.` / `Invalid or expired session token.`) |
| Unknown workspace **or** workspace in another organisation | `404` `Workspace not found.` (no existence leak) |
| Authenticated member below the required role | `403` naming the required role and the caller's role |
| Supabase PostgREST unreachable / failing | `503` `Workspace authorization store is unavailable.` (or `Organisation store is unavailable.`) |
| Built-in `demo` workspace, read endpoints | Public (`anonymous`, `viewer`); mutating verbs return `403` |
| `/api/auth/*` | Always reachable (exempt from the `?workspace=` middleware guard) |
| Uploads, sample workspaces, workspace creation | `require_editor`: authenticated user with `editor`+ in at least one organisation (a personal org is bootstrapped on first login/signup) |

The middleware additionally applies the viewer check to any non-`/api/auth/` request carrying a
private `?workspace=` query parameter, so query-scoped analytics/simulator routes are guarded even
when they do not declare their own role dependency. Every path-scoped `/api/workspaces/{id}…` route
calls `require_workspace_role` explicitly.

---

## 4. Roles & permissions matrix

| Action | `viewer` | `editor` | `admin` | `owner` | Share link |
| --- | :---: | :---: | :---: | :---: | :---: |
| View dashboards, simulators, insights | ✓ | ✓ | ✓ | ✓ | ✓ (scoped) |
| View customer explorer / individual IDs | ✓ | ✓ | ✓ | ✓ | ✗ (default) |
| Download CSV exports / PDF report | ✓ | ✓ | ✓ | ✓ | PDF + agg CSV only* |
| Chat with Pulse AI (workspace digest) | ✓ | ✓ | ✓ | ✓ | ✗ (opt-in only) |
| Upload data, map columns, trigger rerun | ✗ | ✓ | ✓ | ✓ | ✗ |
| Manage connectors & schedules | ✗ | ✗ | ✓ | ✓ | ✗ |
| Edit workspace settings & branding | ✗ | ✓ (defaults) | ✓ (all) | ✓ (all) | ✗ |
| Create/revoke share links | ✗ | ✗ | ✓ | ✓ | ✗ |
| Configure workspace AI key / budget | ✗ | ✗ | ✓ | ✓ | ✗ |
| Delete workspace | ✗ | ✗ | ✗ | ✓ | ✗ |
| Invite/remove members, change roles | ✗ | ✗ | ✓ (non-owner) | ✓ | ✗ |
| Delete organisation / transfer ownership | ✗ | ✗ | ✗ | ✓ | ✗ |

*\*Share links never expose raw customer-level CSVs (`customers.csv`, `targets.csv`) unless an org
admin explicitly enables customer-level sharing.*

**Enforced today (M2 + M3 + account management):** read endpoints and exports = `viewer`+ (public for
`demo`); workspace settings (`PATCH /api/workspaces/{id}`), rerun (`POST …/run`), job cancel/retry
(`POST …/jobs/{job_id}/cancel|retry`), uploads, sample creation and new workspaces = `editor`+;
delete workspace = `owner` only. Account management (in `supabase`/`required` modes only; `local`
returns `403`): create organisation (any signed-in user, becomes `owner`), rename organisation /
org settings = `admin`+; list members = any member; invite/list/revoke invitations, change
non-owner roles, remove non-owner members = `admin`+; admins cannot modify or remove an `owner` and
nobody can change their own role or remove themselves (`400`); the `owner` role is only moved with
owner-only `POST /api/orgs/{org_id}/transfer-ownership` (target promoted, caller demoted to
`admin`); assigning `owner` through `PATCH` returns `422`. Acceptance of an invitation requires a
signed-in user whose email matches the invite. Connectors, share links and workspace AI config are
listed for M4–M7 and are not yet exposed as endpoints. The frontend mirrors these rules for UX
(read-only notices, disabled controls, owner-only danger zone, read-only org settings for viewers,
hidden owner controls for admins) while the backend remains the source of truth.

---

## 5. Architecture & data model

### 5.1 High-level components (locked free-tier architecture)

> **Why this split works on $0/month:** **Vercel Hobby** serves both the React SPA and the slim
> Python FastAPI API (500 MB bundle, 300s Fluid Compute timeout) from **one same-origin URL** (no
> CORS setup). Heavy ML training dependencies (`scikit-learn`, `lightgbm`, `xgboost`) stay out of
> the Vercel bundle and run inside **GitHub Actions** (`workflow_dispatch` + cron), writing trained
> artifacts to **Supabase Storage** and updating job state in **Supabase Postgres**.

```text
Browser / Share viewer
        │ HTTPS (same-origin, zero CORS)
        ▼
Vercel Hobby (Free — 100 GB/mo bandwidth, personal/non-commercial)
  ├─ Static SPA (frontend/dist)
  └─ Slim Python FastAPI API (/api/* — 500 MB bundle, 300s max duration)
       ├─ Verifies Supabase JWTs (or RP_AUTH_MODE=local in dev/CI)
       ├─ Reads cached JSON/Parquet artifacts from Supabase Storage
       ├─ Runs simulators, ReportLab PDF, CSV exports & Pulse AI streaming
       └─ Dispatches GitHub Actions workflow_dispatch for training/sync jobs
        │
        ├──► Supabase Free (Auth + Postgres + Storage)
        │      ├─ Auth: 50,000 MAUs (email/password, magic links, Google/GitHub OAuth)
        │      ├─ Postgres: 500 MB DB + Row Level Security (RLS) for tenant isolation
        │      └─ Storage: 1 GB total, 50 MB max/file (optional: Cloudflare R2 10 GB free*)
        │
        └──► GitHub Actions (free ML worker via workflow_dispatch + scheduled cron)
               ├─ Installs full ML deps (scikit-learn, lightgbm, xgboost, pandas)
               ├─ Downloads staged upload from Supabase Storage
               ├─ Runs 01_prepare_data.py + 02_train_models.py on high-RAM runners
               ├─ Publishes versioned JSON/Parquet artifacts back to Supabase Storage
               └─ Updates job progress & active_version in Supabase Postgres
```

*\*Optional upgrade (still $0/month, card required): Cloudflare R2 gives 10 GB/mo + zero egress if
Supabase's 1 GB / 50 MB file cap ever gets tight.*
*Note on free-tier operational limits:* Supabase Free pauses after **7 days of inactivity** (can be
resumed in the dashboard or kept alive by a lightweight weekly scheduled check); Supabase Free has no
automated daily backups (add a weekly `pg_dump` via GitHub Actions if storing real data); Vercel
Hobby is for personal/non-commercial use only.

### 5.2 Core relational tables (Supabase Postgres + RLS)

- **`users`**: `id`, `email` (unique, citext), `password_hash` (nullable for OIDC), `display_name`, `email_verified_at`, `disabled_at`, `created_at`.
- **`sessions`**: `id` (hashed token), `user_id`, `expires_at`, `revoked_at`, `user_agent_hash`, `created_at`.
- **`organisations`**: `id`, `name`, `slug`, `branding_json` (logo key, accent, footer, show_powered_by), `created_at`.
- **`memberships`**: `org_id`, `user_id`, `role` (`owner|admin|editor|viewer`), `invited_by`, `created_at` (unique `(org_id, user_id)`).
- **`invitations`**: `id`, `org_id`, `email`, `role`, `token_hash`, `expires_at`, `accepted_at`.
- **`workspaces`**: `id`, `org_id`, `name`, `kind` (`uploaded|sample|connector`), `state`, `active_version_id`, `config_json`, `mapping_json`, `created_by`, `created_at`, `updated_at`, `deleted_at`.
- **`workspace_versions`**: `id`, `workspace_id`, `version_num`, `storage_prefix`, `manifest_json`, `counts_json`, `windows_json`, `quality_json`, `source_summary_json`, `created_at`.
- **`jobs`**: `id`, `workspace_id`, `kind` (`pipeline|connector_sync`), `state` (`queued|running|cancelling|cancelled|succeeded|failed`), `stage`, `progress_pct`, `attempts`, `max_attempts`, `error_code`, `error_message`, `log_storage_key`, `queued_at`, `started_at`, `finished_at`, `created_by`.
- **`share_links`**: `id`, `workspace_id`, `version_id` (nullable = track active version), `token_hash`, `label`, `passcode_hash` (nullable), `allow_customer_data` (bool, default false), `allow_ai` (bool, default false), `expires_at`, `revoked_at`, `last_accessed_at`, `access_count`, `created_by`, `created_at`.
- **`connectors`**: `id`, `workspace_id`, `type` (`s3_csv|shopify|woocommerce|stripe|amazon`), `status` (`active|paused|error`), `encrypted_credentials`, `config_json`, `mapping_json`, `schedule_cron`, `next_run_at`, `last_sync_at`, `last_cursor`, `created_at`.
- **`connector_runs`**: `id`, `connector_id`, `job_id`, `rows_fetched`, `rows_new`, `state`, `error_summary`, `started_at`, `finished_at`.
- **`workspace_ai_configs`**: `workspace_id`, `provider`, `model`, `base_url`, `encrypted_api_key`, `monthly_token_cap`, `enabled`, `updated_by`, `updated_at`.
- **`ai_usage_ledger`**: `id`, `org_id`, `workspace_id`, `user_id`, `input_tokens`, `output_tokens`, `estimated_cost_usd`, `status`, `created_at`.
- **`audit_events`**: `id`, `org_id`, `actor_user_id`, `action`, `target_type`, `target_id`, `metadata_json` (no secrets/PII), `created_at`.

---

## 6. Key feature designs

### 6.1 Share links
- Generated as 256-bit random tokens; **only SHA-256 hash stored** in DB.
- Viewed at `/s/<token>` — loads a stripped read-only dashboard shell with no workspace switcher,
  no settings, no upload button, and a banner showing snapshot name, date range, and expiry.
- Default scope hides Customer Explorer, individual customer IDs, `customers.csv`, `targets.csv`,
  and Pulse AI unless explicitly enabled on the link.
- Optional passcode (Argon2id) exchanges for a short-lived share-scoped `HttpOnly` cookie.
- Revocation takes effect immediately on the next request (no long-lived client-side JWTs).

### 6.2 White-label PDF reports
- Org-level defaults + optional workspace overrides: `brand_name`, `logo` (PNG/JPG validated, ≤ 1 MB,
  re-encoded via Pillow to strip metadata/EXIF), `primary_color` (hex validated), `footer_text`,
  `hide_powered_by` flag.
- ReportLab generator in [exports.py](../backend/app/exports.py) accepts a `BrandConfig` object;
  when absent (demo / local default), keeps current RetailPulse styling.
- Logo fetched safely from internal storage adapter (never arbitrary remote URLs — prevents SSRF).

### 6.3 Scheduled data connectors
- Every connector implements one narrow interface:
  `test_connection(creds, cfg)` → `fetch_orders(creds, cfg, cursor)` → canonical staging table →
  existing `normalize.py` + `run_workspace.py` pipeline.
- **Incremental + idempotent:** store `last_cursor` (e.g. `updated_at` / S3 ETag); deduplicate on
  `(invoice, stock_code, invoice_date, quantity, price)` or source line ID before merging.
- **Priority order:**
  1. `s3_csv`: scheduled pull of latest CSV/XLSX from an S3-compatible bucket/prefix (lowest risk, works with any ERP/ETL).
  2. `shopify`: OAuth / read-only Admin API (`read_orders`, `read_products`) with cursor pagination.
  3. `woocommerce` / `stripe` / `amazon`: add behind the same adapter interface once S3 + Shopify are proven.
- **Failure handling:** exponential backoff on transient 429/5xx, mark connector `error` after 3
  consecutive failures, never overwrite a working `active_version`, surface alert banner to admins.

### 6.4 Workspace AI keys, budgets & streaming
- Precedence: workspace key → org key → global server key (if allowed by policy) → disabled.
- Keys encrypted with envelope/Fernet-style key from `RP_ENCRYPTION_KEY` (versioned key ID for rotation).
- **Streaming:** add `POST /api/assistant/stream` (SSE: `event: delta`, `event: done`, `event: error`)
  keeping `POST /api/assistant/chat` for backwards compatibility and tests. Support client abort
  (`AbortController`) so stopped replies terminate the upstream provider stream.
- **Quotas:** enforce per-org / per-workspace monthly token cap before starting a request; record
  prompt/completion tokens in `ai_usage_ledger`. Keep UI free of provider/model names (readiness +
  usage meter only).

---

## 7. API additions (high level)

Existing `/api/*` analytics, simulator, explorer, export, and upload routes remain, now guarded by
auth + RBAC (or valid share token for read-only routes).

| Group | Endpoints (representative) |
| --- | --- |
| Auth | **Implemented (M2 + M3):** `POST /api/auth/login`, `POST /api/auth/signup`, `POST /api/auth/logout`, `GET /api/auth/me`, `POST /api/auth/refresh`, `POST /api/auth/forgot-password`, `POST /api/auth/resend-confirmation`, `POST /api/auth/reset-password` (thin proxies to Supabase Auth `/auth/v1/token`, `/auth/v1/signup`, `/auth/v1/logout`, `/auth/v1/user`, `/auth/v1/recover`, `/auth/v1/resend`, `/auth/v1/verify`, PKCE `token?grant_type=pkce`; cookies `sb-access-token` + `sb-refresh-token`). Planned: optional `GET /api/auth/oidc/{provider}` |
| Orgs & members | **Implemented (M2 + account management):** `GET /api/orgs`, `POST /api/orgs` (201, creator becomes `owner`), `PATCH /api/orgs/{org_id}` (rename; `admin`+), `GET /api/orgs/{org_id}/members` (members + `my_role`, emails resolved via Supabase Admin API best-effort), `PATCH /api/orgs/{org_id}/members/{user_id}` (`viewer|editor|admin` only; `owner` -> 422), `DELETE /api/orgs/{org_id}/members/{user_id}`, `POST /api/orgs/{org_id}/transfer-ownership` (owner only), `GET|POST /api/orgs/{org_id}/invites`, `DELETE /api/orgs/{org_id}/invites/{invite_id}`, `GET /api/invites/{token}` (preview), `POST /api/invites/accept`. Tokens are `secrets.token_urlsafe(32)`; only the SHA-256 hash is stored; 7-day TTL; no invitation email is sent (share the returned `/invite/<token>` path). Planned: `GET/PATCH /api/orgs/{org_id}/branding` (M4), `GET /api/orgs/{org_id}/audit` (M7), organisation deletion |
| Share links | `GET/POST /api/workspaces/{id}/shares`, `DELETE /api/workspaces/{id}/shares/{share_id}`, `GET /api/share/{token}/bootstrap`, `POST /api/share/{token}/unlock` |
| Connectors | `GET/POST /api/workspaces/{id}/connectors`, `POST /api/workspaces/{id}/connectors/test`, `PATCH/DELETE /api/workspaces/{id}/connectors/{cid}`, `POST /api/workspaces/{id}/connectors/{cid}/sync`, `GET /api/workspaces/{id}/connectors/{cid}/runs` |
| Jobs | **Implemented (M2 + M3):** `GET /api/workspaces/{id}/jobs[/{job_id}]`, `POST /api/workspaces/{id}/jobs/{job_id}/cancel`, `POST /api/workspaces/{id}/jobs/{job_id}/retry`, plus worker-only `POST /api/internal/jobs/callback` (shared-secret header `X-RP-Worker-Token`). Durable mode (`RP_JOB_MODE=github|durable|postgres`) persists jobs/versions in Postgres and dispatches `.github/workflows/train-workspace.yml` via `workflow_dispatch` |
| AI config & stream | `GET/PUT/DELETE /api/workspaces/{id}/ai-config`, `GET /api/workspaces/{id}/ai-usage`, `POST /api/assistant/stream` |
| Ops | **Implemented (M3):** `GET /api/healthz` (liveness, minimal JSON), `GET /api/readyz` (auth + DB + storage + job dispatch check). Planned: `GET /api/orgs/{org_id}/audit` |

---

## 8. Public-hosting hardening checklist

- **Transport & headers (M3 implemented, HSTS at proxy still required):** HTTPS enforced at reverse
  proxy; HSTS. The API sends a strict CSP (`default-src 'self'; script-src 'self'; style-src 'self'
  'unsafe-inline'; connect-src 'self' + RP_ALLOWED_ORIGINS; img-src 'self' data: blob:; object-src
  'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`), `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`,
  `Permissions-Policy`, `Cross-Origin-Opener-Policy: same-origin` and `Cache-Control: no-store` on
  `/api/`. `vercel.json` carries matching headers for static assets. `Referrer-Policy: no-referrer`
  on future `/s/<token>` pages is still to do (M4).
- **CORS & CSRF (M3 implemented):** explicit origin allow-list in `RP_ALLOWED_ORIGINS`; `SameSite=Lax`
  cookies; unsafe methods (`POST`/`PUT`/`PATCH`/`DELETE`) with a cross-origin `Origin` header are
  rejected with `403` in hosted modes. A per-session CSRF token/double-submit is still optional
  hardening (M7).
- **Rate limiting (not started, M7):** per-IP + per-user limits on login, password reset, share unlock,
  upload, PDF generation, and AI chat/stream.
- **Uploads & logos (not started beyond Phase 1 caps, M4/M7):** preserve Phase 1 size/row/column caps;
  add virus/content-type sniffing option; re-encode uploaded brand logos via Pillow; never serve user
  uploads from the same HTML origin.
- **Secrets & logs (partly implemented):** never log passwords, session tokens, connector credentials,
  AI keys, share tokens, or raw order rows; hosted assistant status and `/docs` are redacted/disabled;
  audit events are best-effort metadata only. Structured log redaction for worker/connector logs is
  still to review as those features land.
- **Containers (not started, M3 remainder):** multi-stage non-root `Dockerfile` + `docker-compose.yml`
  (api, worker, postgres, redis, reverse proxy, minio/local volume), `.dockerignore` excluding `.env`,
  `data/raw/`, `data/workspaces/`, `.gstack/`, `node_modules/`. No Docker CLI is available in the
  current dev environment and the hosted design uses GitHub Actions + Supabase instead.
- **Observability (M3 partial):** `/api/healthz` liveness and `/api/readyz` readiness (auth, database,
  storage, durable dispatch) implemented; structured JSON logs with request IDs, job duration/failure
  metrics, and an error-tracking hook (e.g. optional Sentry DSN) remain for M7.

---

## 9. Testing & QA plan

- **Auth & RBAC matrix tests:** automated test iterating every endpoint × (`anonymous`, `viewer`,
  `editor`, `admin`, `owner`, `other-org user`, `revoked session`) proving zero cross-tenant reads
  or writes. **Implemented (M2):** `backend/tests/test_phase2_m2.py` runs this matrix against an
  in-memory fake Supabase (Auth + PostgREST) — every read route and export for each member role,
  anonymous 401s, cross-tenant 404s, role thresholds for patch/run/delete/upload, owner-scoped
  staged uploads (viewer 403, other-editor 404, failed attempts leave the file intact), demo
  public-readonly, DB-unavailable 503s, docs/assistant-status redaction, session revocation via
  logout + token-cache flush, and `required` alias behaviour. Browser QA covered sign-in/sign-up,
  demo preview, role-gated controls and owner deletion against a local fake Supabase stack.
- **Share-link tests:** token hashing, expiry, immediate revocation, passcode brute-force rate limit,
  blocked customer-PII endpoints/CSVs when `allow_customer_data=false`.
- **Storage & job tests:** worker retry/backoff, cancellation, duplicate-run rejection, atomic
  version swap on failed connector sync, container restart preserves queued/running state.
  **Implemented (M3):** `backend/tests/test_phase2_m3.py` runs against the same fake Supabase
  (Auth + PostgREST + Storage) and covers: hosted workspace publish/hydrate/remote listing and remote
  object deletion; staged upload publish/hydrate/delete; durable job create → `workflow_dispatch` call
  → one-active-job conflict → cancel (idempotent, workspace restored) → retry; dispatch-failure
  marking; stale-job recovery; worker callback shared-secret auth; remote worker success
  (publishes version + `workspace.json`, prunes deleted objects, updates Postgres job/version rows),
  failure (keeps previous active version, marks job failed) and cancelled-job skip; forgot-password /
  resend-confirmation generic responses; reset-password via `token_hash`, PKCE `code`, recovery
  `access_token`; refresh-cookie `/api/auth/me` refresh, `/api/auth/refresh`, logout clearing both
  cookies; `/api/healthz`, `/api/readyz` (503 on storage/DB failure when hosted); security headers;
  Origin CSRF rejection; docs hidden.
- **Account-management tests (implemented):** `backend/tests/test_phase2_accounts.py` adds 15 tests
  against the extended fake Supabase (now with `invitations` and the Admin API user lookup):
  local-mode `403`, anonymous `401`, Origin CSRF rejection, organisation create/rename, member list,
  role hierarchy (`admin` vs owner targets, self-change `400`, `owner` via PATCH `422`), member
  removal, invite create/list/revoke, invite preview, accept (new member + existing member keeps
  role), expired invite `410`, tampered/replayed token `404`, wrong-email `403`, ownership transfer
  plus rollback when the demotion fails, and DB-outage `503`. Total suite: **154 passed** (79 Phase 1
  + 6 M1 + 40 M2 + 14 M3 + 15 account-management).
  Still missing: live Supabase/Vercel integration tests, container/compose boot test, worker
  kill-mid-job test against real GitHub Actions, retry/backoff policy beyond single re-dispatch,
  automated frontend tests (account-management UI was verified by browser QA against a fake
  Supabase stack: rename, role change, invite create/copy-link/revoke/accept via `/invite/<token>`,
  member removal, ownership transfer to an admin and back, viewer read-only view).
- **Connector tests:** mocked S3 bucket + mocked Shopify API covering pagination, cursor
  idempotency, partial errors, invalid credentials, and schema mismatch.
- **AI tests:** encrypted key round-trip, never returned in GET responses, SSE streaming chunks +
  client abort, monthly token cap blocks over-quota requests.
- **Frontend tests:** Vitest/RTL or Playwright coverage for login/logout, invite accept, role-gated
  controls, share view `/s/<token>`, white-label settings, connector setup, and streaming chat.
- **CI additions:** run Alembic upgrade/downgrade check on ephemeral Postgres, authz test suite,
  container build check, and dependency vulnerability scan (`pip-audit` / `npm audit`).

---

## 10. Milestones and implementation order

| Milestone | Scope | Exit criteria |
| --- | --- | --- |
| **M0 — Lock decisions** | Resolve §11 (D1–D8); choose auth, DB, queue, storage, and connector scope | Decisions signed off in this doc |
| **M1 — DB, migrations & storage adapter** ✅ | Supabase Postgres + RLS migration (`supabase/migrations/0001_phase2_schema.sql`), zero-SDK local/Supabase storage adapter, Vercel config, ML worker workflow | Shipped in `fa3eda7`: schema applies cleanly, storage tests pass, `local` mode intact |
| **M2 — Auth, orgs & RBAC** ✅ | Supabase Auth proxy (`login`/`signup`/`logout`/`me`) + `HttpOnly` session cookie, org listing & personal-org bootstrap, PostgREST RBAC helpers, `require_editor` / `require_workspace_role` / middleware guard, workspace registration + audit events, CORS allow-list, docs & assistant-status hardening, role-gated frontend (auth screen, account menu, workspace switcher, settings). **Account management (shipped in the following commit):** org create/rename, member list/role change/removal, hashed single-use invitations with preview/accept/revoke (`/invite/<token>`, no email sent), owner-only ownership transfer, org settings/create-org/invite UI, `test_phase2_accounts.py` (15 tests) and fake-Supabase browser QA. Not built: organisation deletion, invite emails | Shipped: full role × endpoint matrix passes with mocked Supabase (`test_phase2_m2.py`); account-management flows pass in `test_phase2_accounts.py` and fake-Supabase browser QA; `local` mode, demo and Phase 1 suites intact |
| **M3 — Durable worker & containers** 🟡 **Hosted durability DONE; containers NOT built** | **Done:** Supabase Storage mirror for workspace versions/source/meta/jobs (`backend/app/hosted.py`, `storage.py`, wired into `workspaces.py`/`uploads.py`), durable Postgres job queue + version rows (`db.py`, `jobs.py`, migration `0002_hosted_jobs.sql`), GitHub Actions `workflow_dispatch` + remote worker (`backend/worker/run_remote_job.py`, `.github/workflows/train-workspace.yml`), cancel/retry/startup recovery/worker callback, password reset + email confirmation resend + refresh-token session lifecycle, security headers/CSP + Origin CSRF check, `/api/healthz` + `/api/readyz`, cancel/retry UI, `test_phase2_m3.py` (14 tests). **Remaining:** `Dockerfile` + `docker-compose.yml` + `.dockerignore` (no Docker CLI available locally; locked stack D1–D4 uses Vercel + Supabase + GitHub Actions instead), live Supabase/Vercel provisioning, real worker kill-mid-job drill | Exit criteria partially met: storage hydration/publish, durable dispatch, cancellation, dispatch-failure recovery and stale-job recovery pass against fake Supabase; **compose stack / container boot and live hosted E2E not verified** |
| **M4 — Share links & white-label PDF** | `/s/<token>` read-only shell, revocation/expiry/passcode, org/workspace branding + logo upload in ReportLab | **Not started.** Share-link security tests pass; branded PDF verified visually |
| **M5 — Connectors (S3 CSV + Shopify)** | Adapter interface, encrypted creds, cursor sync, cron scheduler, run history UI | **Not started.** Mocked + sandbox sync runs idempotently; failed sync keeps previous version |
| **M6 — Workspace AI keys, budgets & streaming** | Encrypted per-workspace AI config, usage ledger/caps, SSE streaming UI with abort | **Not started.** Streaming UX verified; key never leaks; quota enforcement tested |
| **M7 — Hardening, QA & release** | Security headers, rate limits, CSP, Playwright E2E, runbook/backup/restore drills, docs & release | **Not started** (CSP and basic security headers shipped early in M3; rate limits, E2E, live drills and release remain). Definition of done (§12) met; staging penetration checklist clear |

---

## 11. Decisions (D1–D4 locked for free-tier stack; D5–D8 proposed)

| ID | Decision | Selected / Proposed | Notes |
| --- | --- | --- | --- |
| D1 | **Auth strategy (Locked)** | **Supabase Auth** (50,000 MAUs free: email/password, magic link, Google/GitHub OAuth) + JWT verification in FastAPI | Replaces custom Argon2id/session tables while keeping `RP_AUTH_MODE=local` for dev/CI |
| D2 | **Metadata DB (Locked)** | **Supabase Postgres** (500 MB free) with SQL migrations + Row Level Security (RLS); SQLite/local JSON kept for offline dev/tests | Zero DB hosting cost; no automatic backups on free tier (use scheduled dump if needed) |
| D3 | **Hosting & Storage (Locked)** | **Vercel Hobby** (React SPA + slim FastAPI API on one origin) + **Supabase Storage** (1 GB, 50 MB max/file; optional R2 10 GB later) | Zero CORS, fast cold starts, $0/month personal/non-commercial |
| D4 | **Python API & ML Worker (Locked)** | **Vercel Fluid Compute** (slim FastAPI API, 500 MB bundle, 300s timeout) + **GitHub Actions** (`workflow_dispatch` + cron) for heavy ML training | Keeps ML deps out of Vercel; total bill **$0/month** |
| D5 | First connectors (Proposed) | S3/GCS CSV drop + Shopify Admin API; defer WooCommerce/Stripe/Amazon to M5b | Scheduled via GitHub Actions cron or Supabase Edge Functions |
| D6 | Share-link defaults (Proposed) | Opaque token, 30-day default expiry, customer explorer & AI off by default, revocable immediately | Minimises accidental PII or cost exposure |
| D7 | White-label scope (Proposed) | Brand name, logo (≤ 1 MB PNG/JPG), accent color, footer text, optional `hide_powered_by` | Applied to PDF first; custom domain/email templates later |
| D8 | Billing vs usage caps (Proposed) | Hard/soft monthly token caps + usage ledger only; no Stripe checkout in Phase 2 | Keeps Phase 2 $0/month and focused on multi-team use |

---

## 12. Definition of done

Phase 2 is complete when all of the following are demonstrably true:

1. **Zero regressions in local/demo mode:** `RP_AUTH_MODE=local` still runs the UCI demo and Phase 1
   upload/sample flows with all existing `pytest` and `smoke_test.py` checks green.
2. **Strict tenant isolation:** automated authz matrix tests confirm no user can read, modify,
   export, or query AI context for another organisation's workspace.
3. **Production safety enforced:** `RP_AUTH_MODE=required` fails fast on missing secrets/CORS,
   enforces HTTPS/security headers/rate limits, and keeps `/docs` restricted.
4. **Durable ops proven:** Docker Compose stack runs API, worker, DB, and storage; interrupting a
   worker recovers cleanly without corrupting active workspace versions; backup/restore drill passes.
5. **Share links & branding work:** `/s/<token>` respects expiry/revocation/passcode and hides
   customer-level PII by default; branded PDFs render cleanly with validated logos.
6. **Connectors work idempotently:** S3 CSV and Shopify (mocked/sandbox) sync on schedule, keep
   previous versions on failure, and store credentials encrypted.
7. **Workspace AI & streaming work:** keys are encrypted and never returned, SSE streaming supports
   cancel/retry, token caps enforce limits, and UI still hides provider/model names.
8. **CI & docs updated:** GitHub Actions runs build, tests, migrations, and container build; handbook,
   runbook (auth/DB/backups/key rotation), status, and README reflect Phase 2; release tagged/pushed.

**Status against the definition of done (2026-12-30):**
1. ✅ local/demo mode tests green (`154 passed`, smoke `24/24`).
2. 🟡 tenant isolation proven against mocked Supabase (`test_phase2_m2.py` + `test_phase2_accounts.py`),
   not yet against live Postgres RLS.
3. 🟡 auth fail-fast, security headers/CSP, `/docs` restriction and Origin checks implemented;
   HTTPS/HSTS at the proxy and rate limits are not implemented yet.
4. 🟡 durable Postgres + GitHub Actions worker, cancellation, stale-job recovery and atomic version
   publish implemented and tested with fake Supabase; **no Docker Compose stack or live worker drill**.
5–7. ❌ M4 (share links/branding), M5 (connectors), M6 (workspace AI streaming) not started.
8. 🟡 CI runs build + 154 tests + smoke; migrations/container build not in CI; docs updated through M3
   and account management; no release tag.
