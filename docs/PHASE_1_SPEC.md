# Phase 1 Specification — Bring Your Own Data

> **Status: SHIPPED (`0d6e7d5`, polished `b53af2d`).** Phase 1 is implemented across backend,
> pipeline, samples, exports, tests, frontend UI and screenshots; GitHub Actions CI was added in
> `b53af2d` and Phase 2 starts from `fa3eda7`. This document remains the design contract and
> acceptance checklist (hosted auth/RBAC from Phase 2 M2 is additive; `RP_AUTH_MODE=local` keeps the
> Phase 1 local-only boundary).

| | |
| --- | --- |
| **Last updated** | 2026-12-29 |
| **Code baseline** | `main` at `0d6e7d5` (Phase 1) + `b53af2d` (polish/CI) + `fa3eda7` (Phase 2 M1) |
| **Depends on** | [Handbook](PROJECT_HANDBOOK.md) · [Runbook](RUNBOOK.md) · [Status](STATUS.md) |
| **Primary outcome** | A user can upload their own order export (or load a sample), map columns, run the existing analytics pipeline in an isolated workspace, use every supported dashboard page/simulator/assistant on that data, and export results — while the bundled UCI demo stays unchanged |

---

## 1. Why Phase 1 exists

RetailPulse v1.0 only analyses one fixed public dataset. For another retailer, consultant, analyst
or educator, the app is a benchmark/demo but cannot answer questions about their own store. Phase 1
turns it into a **multi-dataset, bring-your-own-data** tool while keeping the UCI demo as the
zero-setup default.

**Success statement:** a non-technical user with a CSV or Excel order export can, in the browser:
choose or create a workspace → upload the file → map a few columns with preview and auto-detection →
review validation and settings → run the pipeline with visible progress → use the six pages,
simulators, customer explorer, Pulse AI and exports on their own numbers. If their data cannot
support a module (e.g. no customer IDs for churn), the app says so clearly instead of showing wrong
or empty charts.

**Guiding principles**

1. **Demo parity first:** no workspace parameter means the existing UCI demo and its numbers.
2. **Never mislead:** unsupported or unestimable modules are disabled with a plain-language reason;
   every computed output carries the dataset/config that produced it.
3. **Isolation by construction:** every artifact path, cache key and assistant digest is scoped to a
   workspace; one workspace can never read or overwrite another.
4. **Progressive disclosure:** upload is optional; people who just want the demo never see extra
   friction.
5. **Local-first, honest security boundary:** Phase 1 is single-user/local. Accounts, roles and
   safe public multi-tenant hosting remain Phase 2.
6. **Reuse the v1 pipeline and UI:** parameterise and wrap the existing analytics; avoid a parallel
   analytics implementation.

---

## 2. Scope

### 2.1 In scope

| ID | Capability |
| --- | --- |
| P1-01 | Workspaces: built-in read-only **UCI demo** workspace + user-created uploaded workspaces; list/create/rename/delete; active workspace persisted in the browser |
| P1-02 | File intake: CSV, XLSX, XLS upload with sheet selection when needed; staged upload; size/row limits; column introspection and sample preview |
| P1-03 | Column mapper: auto-suggested mappings for required/optional canonical fields, manual override, validation, downloadable template, preview of normalized rows |
| P1-04 | Validation & quality report: file/schema/date/numeric checks, dropped-row counts with reasons, anonymous-customer share, min-data checks |
| P1-05 | Parameterised pipeline: workspace-scoped paths, configurable currency, default margin, forecast horizon, observation windows, categories, fallbacks and module availability |
| P1-06 | Background jobs: staged run progress, logs, state machine, per-workspace locking, atomic publish, restart recovery; no UI blocking during training |
| P1-07 | Workspace-scoped API: all existing analytics/explorer/simulator/assistant endpoints accept an optional `workspace` (default demo); caches keyed by workspace/version |
| P1-08 | Adaptive handling: generic categories (mapped, keyword fallback, `Other`), currency formatting, derived snapshots/cutoffs, minimum-data thresholds and graceful module disablement |
| P1-09 | Frontend: workspace switcher, upload/mapping/settings run wizard, progress and error states, module-unavailable states, delete confirmation, mobile support |
| P1-10 | Exports: CSV for forecast, segments/customer lists, churn/CLV win-back targets, pricing/targeting scenario summary; management PDF summary |
| P1-11 | Sample datasets: keep UCI demo; add at least two small **synthetic** vertical datasets (e.g. grocery/supermarket and fashion/apparel) with preset mappings so visitors can try the flow without their own file |
| P1-12 | Pulse AI grounded in the active workspace's digest/config/availability, with suggestions adapted to missing modules and no cross-workspace data |
| P1-13 | Tests, docs and QA: workspace isolation/API/pipeline tests, browser QA, runbook/status/README updates, updated screenshots |

### 2.2 Out of scope (Phase 2/3 or later)

- Accounts, login, SSO, organisations, teams, RBAC, user-level permissions.
- Public share links, white-label client portals, billing/payments.
- Scheduled connectors (Shopify, WooCommerce, Amazon, Stripe, S3 drop), webhooks, live sync.
- Anonymised cross-customer benchmarks, network integrations, public API for third parties.
- Production database/object storage/queue, container orchestration, model monitoring/drift jobs.
- Real-time ingestion, streaming/websocket updates, mobile native apps, multilingual AI UI (the
  assistant already replies in the user's language).
- Automatic causal/uplift modelling from campaign data.

---

## 3. Users and end-to-end flow

**Primary users:** owner/operator of a small online retailer, e-commerce consultant/fractional
analyst, marketing/CRM analyst, pricing/finance analyst, educator/student using a sample dataset.

### 3.1 Primary flow

1. **Open app** → default `UCI demo` workspace; existing Behaviour unchanged.
2. **Switch/create workspace** from the topbar/sidebar workspace switcher → "Upload your data" or
   "Try a sample dataset".
3. **Upload** a CSV/Excel file (or choose a sample). Backend stages the file, validates basic
   limits, reads columns/sample rows, suggests a mapping.
4. **Map columns** in a table: auto-detected and manually overridable fields, required-field
   markers, preview of first N normalized rows, inline errors for missing/duplicate/invalid fields.
5. **Review settings/validation**: workspace name, currency, default margin, forecast horizon,
   optional category handling; see sample counts, date span, null/invalid counts and predicted
   module availability before running.
6. **Start analysis** → workspace created with status `queued/running`; progress screen shows
   pipeline stages and messages; user can navigate away and come back (job keeps running).
7. **Explore**: on success the workspace becomes active; all supported pages/simulators/explorer/
   assistant use its artifacts; unsupported modules show a clear explanation and what data would
   enable them.
8. **Export**: download CSV datasets and the PDF management summary from the relevant pages.
9. **Manage**: rename, change display/simulator defaults, rerun, or delete an uploaded workspace
   (with confirmation; deletes its files).

### 3.2 Workspace states and UI behaviour

| Workspace state | Meaning | UI |
| --- | --- | --- |
| `draft` | Staged upload/metadata exists, mapping not submitted or validation pending | Wizard open; not selectable as active for analytics |
| `queued` / `running` | Background pipeline job in progress | Progress card (stage, percentage, messages); previous ready version remains served if it exists; upload-only workspace shows "Analysing…" |
| `ready` | Artifacts published | Normal dashboard for that workspace with module availability map |
| `ready_with_warnings` | Ready, but one or more optional modules unavailable/low-confidence | Warning banner + per-page unavailable explanations; supported modules work |
| `failed` | Job failed and no previous ready version, or rerun failed with previous version retained | Error card with stage/message/retry; previous version remains active if present |
| `deleted` (or removed) | Files removed | Removed from switcher; cannot be selected |

---

## 4. Data contract

### 4.1 Canonical internal schema

Uploaded data is normalized into the same internal table shape the existing analytics expect
(`transactions.parquet`: 10 columns). Unmapped input columns are **not retained** after
normalization.

| Canonical field | Type | Mapping requirement | Notes / derivation |
| --- | --- | --- | --- |
| `invoice` | string | **Required** — order/invoice ID | Trimmed string; preserves leading zeros; cancellation detection may use prefix only when configured |
| `invoice_date` | date | **Required** — order date | Parsed to timezone-free date; common unambiguous formats + explicit format option in mapper |
| `description` | string | **Required** — product name/description | Strip HTML tags/extra whitespace like current pipeline |
| `quantity` | numeric | **Required** — quantity | Negative quantities treated as returns/cancellations and excluded (counted) |
| `price` | numeric | **Required (or derive from line revenue)** | Unit price; if mapper maps "line revenue" instead, `price = revenue / quantity` for non-zero quantity |
| `revenue` | numeric | Derived | `quantity × price`, rounded to 2 decimals |
| `stock_code` | string | Optional — product/SKU code | If absent, derive a stable key from normalized `description` so elasticity/product counts still work |
| `category` | string | Optional — category/group | If present, normalized/trimmed, top categories retained plus `Other`; if absent uses classifier/fallback |
| `customer_id` | string/int | Optional — customer ID | Required for segmentation, churn/CLV, explorer and targeting; coerced to stable string then integer surrogate if needed; missing IDs kept for revenue KPIs and excluded from customer-level modelling |
| `country` | string | Optional — country | Missing → `Unknown`; used for country charts and customer records |
| return/cancellation flag | boolean | Optional — is_return / cancelled | If unmapped: negative quantity and/or invoice prefix `C` (configurable toggle) marks return; returns excluded and counted |

**Product-level requirement:** at least one of unit price or line revenue must be mapped. If both
are mapped, unit price wins (or validate they agree within tolerance — lock in M2).

### 4.2 Accepted files and proposed limits

| Item | Proposed default |
| --- | --- |
| Formats | `.csv` (UTF-8, optional BOM, comma/semicolon/tab auto-detect, one sheet), `.xlsx`, `.xls` (sheet picker when multiple non-empty sheets; default first) |
| Max upload size | 100 MB (configurable server-side constant) |
| Max rows / columns | 2,000,000 rows, 80 columns |
| Staged upload lifetime | 24 hours or until workspace creation/failure; deleted after successful normalization |
| CSV parsing | Header row required; quoted fields; strict row validation with count/sample of bad rows (do not silently drop whole file) |
| File safety | Extension allow-list + content parse; sanitize filenames; never execute macros/formulas; no path traversal; read-only Excel parsing (`openpyxl` read-only/data-only) |

### 4.3 Validation and quality report

- File/format/limit errors are rejected **before** workspace creation with actionable messages.
- Mapping errors: missing required field, two fields mapped to the same canonical target, invalid
  option combinations, no usable price/revenue. Return field-level errors + row/column context.
- Row-level issues:
  - unparseable dates or non-numeric quantity/price → counted; rows with unparseable date or
    non-numeric quantity/price are excluded with up to 5 example row numbers;
  - exact duplicates → removed by default (toggle in Review step, default on, matching current
    pipeline); count reported;
  - returns/cancellations/non-positive quantity/price → removed from sales analytics and counted;
  - missing customer ID → kept in revenue/overview/forecast, excluded from customer-level models;
  - missing category → fallback classification; missing country → `Unknown`.
- `quality` report persisted per workspace: raw rows, parsed rows, dropped counts by reason,
  anonymous revenue share, date range, currency, n customers/products/categories, bad-row samples
  (row numbers only, no raw PII), module thresholds and outcomes.
- No silent coercion of ambiguous dates: if date parsing fails above a threshold or format is
  ambiguous, ask for a date format/column mapping instead of guessing day/month order.

### 4.4 Minimum-data rules and module availability (Proposed)

Lock exact numbers in §11/D1. Output per module: `available: true/false`, `reason`,
`warnings[]`, plus a `low_confidence` flag where relevant.

| Module | Proposed minimum | Behaviour below minimum |
| --- | --- | --- |
| Overview | At least 1 valid order line after cleaning | Upload invalid if no valid sales rows |
| Demand Forecast | ≥ 60 distinct weeks with data, ≥ 40 weeks with revenue; holdout 12 weeks if ≥ 78 weeks else 8 weeks; horizon default 8 weeks (config 4–12) | Unavailable with reason below minimum; shorter history warning near threshold |
| Customer Segments | ≥ 100 identified customers with ≥ 1 order; `k` chosen adaptively 2–8 via silhouette rule | Unavailable if fewer customers or no customer ID |
| Churn & CLV | Mapped customer ID; ≥ 12 months span; outcome window 12 months if span ≥ 24 months else 6 months; ≥ 200 modelling customers (≥ 60 churned and ≥ 60 retained for 12-month case) | Unavailable with specific reason (no customer ID / too short / too few customers / one-class outcome) |
| Elasticity / Pricing | At least one category estimable from within-item price variation (e.g. ≥ 10 items with ≥ 8 observed weeks and non-constant price; support thresholds tuned in M2) | Exclude unestimable categories; disable pricing simulator if no category estimable or overall baseline unavailable |
| Campaign Targeting | Segments/risk bands, churn probabilities and CLV scores available (i.e. churn/CLV module ready) | Unavailable with reason; link to what is needed |
| Model Insights | Always available for available modules; lists unavailable modules and reasons | Shows what exists plus gaps; never fabricated comparisons |
| Pulse AI | Always answers with available workspace digest; mentions unavailable modules honestly | — |

---

## 5. Processing pipeline design

### 5.1 Parameterising step 01 (`01_prepare_data.py`)

Refactor into importable functions with an explicit context while keeping thin CLI wrappers:

- **Inputs:** workspace/staging paths, mapping, normalized upload rows, config
  (`outcome_months`, `snapshot_date` optional, `remove_exact_duplicates`, `return_prefix`,
  `category_mode`, `currency`).
- **Remove fixed constants:** `RAW`, `OUT`, `CUTOFF = 2010-12-01`, `OUTCOME_END = 2011-12-01`, and
  hardcoded GBP labels in outputs. The demo workspace supplies the original values explicitly to
  preserve baseline numbers.
- **Generic window derivation (proposed):**
  - snapshot date = max order date (or config override);
  - `outcome_end = snapshot_date`; `cutoff = outcome_end − outcome_months`;
  - features/window use history before cutoff; require enough pre-cutoff history and both churn
    classes;
  - windows actually used are stored in artifacts and shown in UI/assistant.
- **Categories:** mapped category values → trim, collapse whitespace/case; retain categories above
  a minimum revenue/share threshold (proposed: top 10 + `Other`, or fewer if input has fewer);
  if no category column, apply the existing keyword classifier and bucket unmatched as `Other`;
  record mode in metadata. Demo keeps its 11-category taxonomy exactly.
- **Returns/duplicates/cleaning:** apply documented rules and record counters; never silently drop
  rows without a quality counter.
- **Outputs:** same filenames inside workspace `processed/`:
  `transactions.parquet`, `weekly_category.parquet`, `customer_features.parquet`,
  `customer_modeling.parquet` (when customer modelling is possible), `eda_summary.json` with extra
  metadata (`currency`, `module_availability`, `dataset_name`, `quality`).
- **EDA:** currency-agnostic numeric fields (formatting is a frontend/display concern; totals in
  source currency); avoid hard-coded “11 categories”, fixed date strings, or GBP symbols in
  artifact text.

### 5.2 Parameterising step 02 (`02_train_models.py`)

- Accept context (workspace `processed/`, `artifacts/`, config, progress callback/stage writer) and
  write all outputs only inside the workspace's staging directory.
- **Forecast:** derive series list from data categories (no hard-coded 12 series/11 categories),
  holdout length from history rule, horizon from config; skip/flag series with insufficient history;
  retain XGBoost/LightGBM/baseline comparison, quantile P10/P90 bands, drivers and caveats; store
  actual horizon/holdout in artifact.
- **Segmentation:** adaptive `k` (proposed 2–8, silhouette rule); deterministic label assignment
  from RFM profile — preserve the existing five labels/behaviour for demo; for other `k` use a
  documented label pool/rules (e.g. Champions, Loyal Customers, At Risk, Occasional / Regulars,
  Hibernating, plus profile-derived labels) and store recommended actions per label so UI cards
  remain meaningful.
- **Churn/CLV:** derive modelling setup from data/config; same feature family, model candidates,
  holdout metrics, calibration, risk bands and priority targets; handle small samples per §4.4;
  store `modeling_setup` windows/horizon in artifact so UI copy is not hard-coded to 12 months.
- **Elasticity:** estimate per category only where item/week/price-variation support is sufficient;
  attach confidence/availability; produce overall estimate from included items; keep simulator
  clip range and notes; record excluded categories/reasons.
- **Insights/availability:** emit a per-module manifest (`available`, `reason`, `warnings`,
  `low_confidence`) at pipeline finalisation; the API and UI read this manifest rather than
  guessing from missing keys.
- **Demo parity test:** running the refactored pipeline with the demo config reproduces the baseline
  artifacts' headline metrics/row counts (numeric tolerance for floating-point/model randomness),
  including 1,003,214 clean rows, 5,852 customers, selected models and key holdout metrics.

### 5.3 Workspace storage layout (proposed)

```
data/workspaces/                        (git-ignored; local runtime data)
├─ staging/<upload_id>/                 staged upload + preview + suggested mapping (expires 24h)
└─ <workspace_id>/
   ├─ workspace.json                    metadata: id, name, kind (uploaded|sample), created_at,
   │                                    updated_at, source, currency, config, mapping summary,
   │                                    active_version, state, module manifest, warnings
   ├─ versions/<version>/processed/*    processed tables + eda_summary.json
   ├─ versions/<version>/artifacts/*    forecast/segments/churn_clv/elasticity + customer_scores
   ├─ jobs/<job_id>.json                state, stage, progress, timestamps, error, version
   └─ jobs/<job_id>.log                 pipeline stdout/stderr (no raw PII dumping)
```

- **Built-in demo workspace (`demo`)** stays read-only and backed by the existing committed
  `data/processed/` and `backend/artifacts/`; it is not copied into `data/workspaces/`.
- **Atomic publish:** a job writes to `versions/<new_version>/`; on success metadata points
  `active_version` at it; on failure the previous version remains active. Prune old versions after
  a configurable count (proposed keep last 2 successful versions).
- Add `data/workspaces/` to `.gitignore`; sample datasets live under a tracked path (e.g.
  `backend/samples/`) and are seeded into workspaces on first use.

### 5.4 Background jobs (proposed single-node runner)

- API creates a job record, then launches a **subprocess** running the pipeline runner (e.g.
  `backend/pipeline/run_workspace.py --workspace <id> --job <job_id>`), passing config/mapping via
  workspace metadata/files. Subprocess isolates CPU-heavy training from the API process and avoids
  shared-memory corruption.
- Job states: `queued → running → succeeded | failed` (optional `cancelling/cancelled` if cheap to
  add). Per-stage progress updates written atomically to `jobs/<job_id>.json` at each stage:
  `validating`, `cleaning`, `features`, `forecast`, `segments`, `churn_clv`, `elasticity`,
  `finalizing` (0–100% approximate; stage + message is the source of truth, not a fake smooth bar).
- One active job per workspace (reject a second with 409 while running); global concurrency default
  1, configurable. Different workspaces may queue.
- On server startup, mark jobs left `running/queued` as `failed` with "interrupted by restart;
  rerun" (Phase 2 replaces this with a durable queue).
- Job logs trimmed/retained; UI surfaces last message/stage and a concise user-facing error, with
  full log available locally to the operator (not exposed raw to the browser by default).
- Cancellation is optional; if omitted, UI explains the job continues and can be ignored.

---

## 6. Backend and API design

### 6.1 Workspace lifecycle API (new)

All routes under `/api`, JSON except file upload (multipart). Error format follows FastAPI `detail`.

| Method | Endpoint | Purpose / contract |
| --- | --- | --- |
| GET | `/api/workspaces` | List `{items: [{id, name, kind, state, currency, created_at, updated_at, active_version, modules_summary, warnings}]}`; includes built-in `demo` |
| POST | `/api/workspaces/uploads` | Multipart `file` (+ optional `workspace_name`). Validates type/size/limits, stages file, returns `{upload_id, columns: [{name, inferred_type}], sample_rows, row_count, suggested_mapping, sheet_names, selected_sheet}`. 400/413/415 on bad input |
| POST | `/api/workspaces` | Body `{upload_id, name, mapping, config}`. Validates mapping/config, normalizes into a new workspace, starts job. Returns `201 {workspace, job_id}`. 400 field-level errors; 404 expired upload; 409 name conflict only if names must be unique (optional) |
| GET | `/api/workspaces/{id}` | Metadata + config + module manifest + warnings + latest job summary |
| PATCH | `/api/workspaces/{id}` | Rename / edit display/simulator defaults (`name`, `currency`, `default_margin_pct`, `forecast_horizon_weeks`); training-affecting changes require `POST .../run` (return `requires_rerun: true`). Demo immutable except maybe display prefs (proposed: never mutate demo) |
| DELETE | `/api/workspaces/{id}` | Delete an uploaded/sample workspace and all its files/jobs; 400/403 for `demo`; 204/200 response |
| POST | `/api/workspaces/{id}/run` | Queue rerun using stored normalized data/new mapping/config (optional body overrides), returns `{job_id}`; 409 if job active; 400 if workspace has no stored source |
| GET | `/api/workspaces/{id}/jobs` | Recent jobs (id, state, stage, progress, timestamps, error) |
| GET | `/api/workspaces/{id}/jobs/{job_id}` | Job detail for polling; 404 if unknown |
| GET | `/api/workspaces/{id}/exports/{kind}.csv` | `kind` ∈ `forecast`, `segments`, `customers`, `targets`, `scenario`; query filters mirror current page inputs (e.g. `series`, explorer filters, simulator scenario parameters persisted by client or POST-based export). `text/csv` attachment |
| GET | `/api/workspaces/{id}/report.pdf` | Management summary PDF for the active version; `application/pdf` attachment |
| GET | `/api/samples` | List sample datasets (`id`, `name`, `description`, `rows`, `vertical`) — optional if samples are just cards calling `POST /api/workspaces/samples/{id}` |
| POST | `/api/workspaces/samples/{sample_id}` | Create/seed a workspace from a sample dataset using preset mapping/config and start the job; returns `201 {workspace, job_id}` |

Upload staging details: `POST /api/workspaces/uploads` returns a `suggested_mapping` built from
header name synonyms + inferred types (e.g. `invoice`/`invoice_no`/`order_id`, `invoicedate`/
`order_date`, `description`/`product`, `quantity`/`qty`, `price`/`unit_price`, `customer_id`/
`customerid`, `country`, `category`). Validation preview endpoint optional; mapping errors are
returned from `POST /api/workspaces` and in the wizard.

### 6.2 Scoping existing endpoints

- Every existing analytics endpoint accepts an optional **`workspace` query parameter** defaulting
  to `demo`: `/api/health`, `/api/overview`, `/api/forecast`, `/api/segments`, `/api/churn-clv`,
  `/api/customers/filters`, `/api/customers`, `/api/customers/{id}`, `/api/elasticity`,
  `/api/simulate/pricing`, `/api/simulate/targeting`, `/api/insights`.
- `POST /api/assistant/chat` adds optional `workspace` (default `demo`) to the body;
  `GET /api/assistant/status` may accept `?workspace=` for module-aware messaging but readiness
  itself is global. `GET /api/health?workspace=<id>` reports that workspace's artifact presence;
  `/api/health` without param keeps current shape (plus optional additive fields only if needed).
- **Backward compatibility:** omitting `workspace` returns exactly the demo behaviour and keeps all
  24 existing smoke checks passing. Unknown workspace → 404; workspace not ready/failed → 409 with
  state/reason; module unavailable → 409/422 with `{detail, module, reason}` (choose one consistent
  contract in M4 and document in Swagger/docs).
- **Request bodies unchanged** for simulators; workspace selection rides on the query string.
- **Artifact access layer:** replace direct hard-coded path loaders with a resolver keyed by
  `(workspace_id, version)`; caches are keyed by workspace+version and bounded. Successful job
  publication updates the active version in metadata and invalidates/bypasses old cache entries.
- **Simulator defaults:** request bodies carry explicit margin/lift/etc. as today; workspace
  config supplies UI defaults and currency formatting. Pricing response groups/categories from that
  workspace's elasticity artifact only; targeting uses that workspace's scores and segment metadata.
- **Customer explorer:** all filters/search/sort/pagination resolved against the selected
  workspace's scores. Customer IDs are namespaced by workspace in URLs only via the workspace param.
- **Overview/insights:** read workspace EDA/artifact metadata; never mix fields from another
  workspace.

### 6.3 Pulse AI assistant

- `_context_digest` becomes a function of the workspace's active version (and config/availability
  manifest), cached by `(workspace_id, version)`; demo keeps the current digest semantics.
- System prompt includes workspace display name, currency, available/unavailable modules with
  reasons, actual observation/forecast windows, and dataset caveats. Unavailable data must be
  reported as unavailable, not guessed.
- Page descriptions remain route-based; suggestions/chips adapt to available modules (e.g. no
  "Who is about to churn?" chip when churn is unavailable; offer overview/forecast instead).
- Chat requests carry `workspace`; the backend validates it and never falls back to another
  workspace's artifacts. Conversation history stays browser-session only.
- Workspace datasets sent to a third-party model provider are part of the digest — the UI must
  note that assistant answers send the active dataset's summary to the configured provider; local
  Ollama avoids third-party calls.
- Panel still shows only readiness status and the ribbon-`P` mark — no provider/model names.

### 6.4 Exports

| Export | Contents |
| --- | --- |
| Forecast CSV | Long format: `series`, `week`, `kind` (`history`/`backtest`/`forecast`), `actual`, `point`, `p10`, `p90`, optionally metrics header rows/comments; supports `?series=` |
| Segments CSV | Segment summary table + per-customer assignment (`customer_id`, `segment`, RFM scores, recency/frequency/monetary) |
| Churn/CLV targets CSV | Customer list with segment, risk band, churn probability, predicted CLV, historic spend, priority win-back flag; supports explorer filters |
| Scenario CSV | Pricing or targeting inputs + outputs (per-category pricing rows/curve or targeted-vs-blast/segment/sensitivity tables); generated from an explicit request body so exported numbers match the user's scenario, not just defaults |
| Management PDF | Workspace name, generated date, dataset span/size/currency, KPI snapshot, 8-week forecast summary + band caveat, segment highlights, churn/CLV headline metrics and top priority targets, module limitations and responsible-use notes, page-appendix. Generated server-side from active artifacts |

---

## 7. Frontend design

### 7.1 New/changed surfaces

- **Workspace switcher** in topbar/sidebar: current workspace name + Demo/Uploaded/Sample badge,
  list with state, "Upload your data" and "Try a sample" actions, create/rename/delete. Active
  workspace stored in localStorage (UI preference only) and sent as `workspace` on every API call;
  app reload restores it if it still exists, else falls back to `demo` with a message.
- **Onboarding/wizard (modal or full-screen route):**
  1. Choose file / sample dataset. Show privacy note (local storage, strip PII) and limits/template.
  2. Mapping step: preview table (first 5–10 rows), auto-suggested mappings, dropdowns per canonical
     field, required markers, clear mapping, date format selector, optional sheet selector,
     validation messages; shows which modules will be available from the review step.
  3. Review: normalized preview, quality counts, workspace name, currency, default margin, forecast
     horizon, category mode/return toggle as exposed; warnings about missing customer IDs or short
     history.
  4. Run: progress screen with stage list/polling, message log, failure with stage + reason + retry,
     "you can keep browsing demo while this runs".
- **Progress/status page:** job polling (e.g. 1–2 s while running, slower when hidden), resumable
  after reload, success CTA "Open workspace"; failure state with retry; active version indicator.
- **Module-unavailable states** on every page: friendly card explaining why (e.g. "Customer
  segments need a customer ID column and at least 100 identified customers"), with link to
  re-upload/rerun or overview; never render partial/empty charts that look broken.
- **Currency-aware formatting:** `format.ts` accepts currency symbol/code from workspace config
  (GBP default for demo); all labels/tooltips use it; percentile/ROI/lift percentages unchanged.
  Avoid hard-coded `£` in page copy; use a workspace formatting context/hook.
- **Model-window-aware copy:** forecast horizon/holdout, churn/CLV window, segment count/labels
  come from artifacts; no hard-coded "12 months"/"k=5"/"11 categories" where data can vary.
- **Exports UI:** download buttons on Forecast, Segments, Churn & CLV, Simulator and a "Download
  management summary (PDF)" action (Overview/header). Disabled with reason where module/data
  unavailable.
- **Settings:** rename workspace; currency, default margin, forecast horizon (with rerun notice for
  training-affecting changes); delete with confirmation (typed name or explicit dialog for
  non-empty workspaces).
- **Samples:** cards with name, vertical, rows/span summary and "Try this sample" (no upload
  mapping needed; preset mapping shown for transparency).
- **Assistant:** workspace scope indicator in panel; workspace-aware suggestion chips; setup card
  remains global; unchanged visual identity and hidden provider/model names.
- **Responsive/accessibility:** wizard works at 390×844 (stacked mapping rows/cards), switches
  usable by keyboard, labels associated, focus trap/restore in dialogs, loading/aria-live on job
  progress, no horizontal overflow.

### 7.2 Frontend state and API client

- Introduce a small `WorkspaceProvider`/hook (React context) holding workspace list, active id,
  metadata, and loader; pass `workspace` through `useApi`/`usePost` helpers (append query
  parameter) rather than each page hand-building URLs.
- URL strategy: keep existing page routes (optionally sync `?ws=<id>` to active workspace for
  reload/share within a browser; no public sharing); React Router route links preserve active
  workspace through context.
- Poll job status with abortable fetch; stop polling on success/failure/unmount; invalidate page
  data when active workspace or version changes (`useApi` dependency includes workspace key).
- Keep everything typed in `types.ts`; add workspace/upload/job/export types; no new global state
  library required.

---

## 8. Security, privacy and data handling

- **Boundary:** Phase 1 = local/single-user; workspace selection is a data-partition key, **not an
  authorization boundary**. Do not expose an instance holding third-party customer data publicly in
  `RP_AUTH_MODE=local`. Phase 2 M2 adds hosted Supabase Auth + role checks (`supabase`/`required`),
  but TLS-aware deployment hardening and live Supabase verification are still required before public
  customer-data use. Document this in the UI/README.
- **Upload hardening:** validate extension + parsed content, size/row/column limits, sanitize
  filenames, never join user paths outside workspace root, stream/reject oversized files, disable
  Excel macros/external links (read-only/data-only), limit archive expansion by reading workbook
  directly rather than unzipping untrusted zips.
- **PII minimisation:** mapping UI tells users to map only order fields (no names/emails/addresses).
  Unmapped columns are dropped during normalization; staged original files are deleted after
  normalization or 24h expiry; job logs never print row payloads/keys. Only canonical order fields
  remain in workspace storage. Warn that Pulse AI sends the workspace digest (aggregates, segment
  summaries, model metrics) to the configured provider.
- **Workspace file hygiene:** `data/workspaces/` git-ignored; delete endpoint removes the whole
  workspace directory (API refuses demo); upload staging cleanup on expiry/startup; no directory
  traversal via workspace IDs (server-generated IDs, validated pattern).
- **Secrets:** `.env` handling unchanged; workspace files never store AI keys; API errors do not
  include file system paths beyond what is needed; keep `config_path` exposure limited to existing
  local setup card usage.
- **Resource protection:** upload size/row caps, one active job per workspace, global concurrency
  cap, per-job timeout (proposed configurable e.g. 30 min), disk usage guard/cleanup of old
  versions, avoid unbounded `lru_cache` across workspace versions.

---

## 9. Testing and QA plan

### 9.1 Automated tests to add

- **Unit tests:** column-mapping suggestion/validation, date/number parsing + error row counts,
  canonical normalization and derivations (line revenue → unit price, missing stock code, missing
  country), currency formatting, category fallback/bucketing, cutoff/window derivation, threshold
  evaluation/module availability, filename/ID sanitisation.
- **Pipeline integration tests:** synthetic small datasets for each vertical covering (a) full
  happy path, (b) missing customer ID (overview/forecast/elasticity only), (c) short history
  (forecast unavailable/adaptive), (d) no price variation (pricing disabled), (e) returns/duplicates
  counts. Also a **demo parity test** against baseline headline metrics/row counts with fixed seed.
- **API tests:** workspace CRUD, upload errors (type/size/empty/malformed/missing columns/duplicate
  mapping), job lifecycle (409 concurrent, failure states, restart recovery), every existing
  endpoint scoped to two workspaces proving isolation, cache invalidation on new version, exports
  (CSV schema/content, PDF exists/content-type), assistant digest scoping (mock provider captures
  prompt; workspace A prompt never contains B-specific numbers), demo backward compatibility
  (existing smoke tests unchanged and passing).
- **Frontend/browser QA:** wizard happy path CSV and XLSX; mapping errors; progress/failure/retry;
  switching workspaces; unsupported module states; currency formatting; exports; assistant chips
  and reply grounding; delete confirmation; mobile 390×844; zero console errors; no horizontal
  overflow.
- **Static/build checks:** `npm run build`, Python compile/import checks, existing
  `smoke_test.py` 24/24. Add `pytest` as a dev dependency (e.g. `backend/requirements-dev.txt`) or
  stdlib `unittest` if dependency freeze is preferred; wire a CI workflow if available.

### 9.2 Acceptance thresholds

- All existing baseline tests/checks pass unchanged (demo parity + smoke 24/24 + build).
- New automated suite passes in a clean environment and on CI (if CI is added).
- Manual QA checklist across at least desktop 1440×1000 and mobile 390×844 passes with no console
  errors; mid-widths spot-checked.
- Performance target (proposed): upload introspection for a 50 MB CSV returns within 10 s; UI stays
  responsive during training; job progress visible; no cross-workspace latency regression.

---

## 10. Milestones and implementation order

| Milestone | Work | Exit criteria |
| --- | --- | --- |
| **M0 — Lock decisions & fixtures** | Resolve §11; build tiny synthetic fixtures and expected quality outputs; record baseline demo metrics for parity test | Decisions signed off; fixtures committed; baseline snapshot saved in test data |
| **M1 — Workspace store + demo wrapper** | Workspace metadata/layout, server IDs, demo resolver, versioned artifact access, gitignore, minimal CRUD/list API (without upload) | `/api/workspaces` lists demo; existing endpoints work via resolver; smoke 24/24; demo numbers identical |
| **M2 — Parameterise pipeline** | Refactor step 01/02 into functions/CLI with workspace context; windows/config/categories/availability; run on synthetic fixture; demo parity | Pipeline runs on demo config with parity; synthetic fixture produces artifacts/manifest; unit/integration tests for step 01/02 |
| **M3 — Upload, mapping, validation, jobs** | Staging upload endpoint, CSV/Excel introspection, mapping validation, normalization, subprocess job runner, atomic publish, progress/state files, failure/restart handling | API smoke/tests cover full upload→job→ready, bad inputs, isolation, atomic failure; uploads scoped |
| **M4 — Scope existing API + assistant** | Workspace query param on all endpoints, resolver/cache keys, module-unavailable errors, workspace-aware assistant digest/suggestions, `health` per workspace | Two-workspace isolation tests pass; assistant mock prompt tests pass; baseline smoke unchanged |
| **M5 — Frontend workspace/wizard/states** | Workspace context/switcher, upload + mapping + review + progress wizard, unavailable states, currency formatting, settings/delete, assistant adaptations | Browser QA flow works at desktop + mobile; no console errors; active workspace persists; unsupported modules explain themselves |
| **M6 — Samples + exports** | Synthetic sample datasets/seed flow; CSV exports (forecast, segments, customers, targets, scenario); management PDF report | Exports open correctly and match UI numbers; samples run end-to-end; PDF downloaded and checked |
| **M7 — Verification, docs, release** | Automated test suite, full browser QA, performance/bounds checks, README/screenshots/handbook/runbook/status updates, commit/push | Definition of done (§13) met; docs updated; remote `main` verified |

Each milestone ends with a green build/tests and a [STATUS.md](STATUS.md) update; do not start M5
before M4 isolation tests pass.

---

## 11. Decisions to lock before coding

| ID | Decision | Proposed default | Notes |
| --- | --- | --- | --- |
| D1 | Minimum-data thresholds for forecast, segments, churn/CLV, elasticity; adaptive windows/k | Table in §4.4: 60 weeks forecast; 100 customers segments; 12-month outcome if ≥ 24 months span (else 6 months), ≥ 200 modelling customers; item support thresholds for elasticity | Drives module manifest, UI messaging and test fixtures; tune with synthetic fixtures in M0 |
| D2 | Returns/cancellations and duplicate handling for arbitrary uploads | Negative quantity (and optionally configured invoice prefix) = return excluded and counted; exact duplicates removed by default with a visible toggle/count | Prevents silent data loss; keep demo behaviour identical |
| D3 | Category handling when no category column / too many categories | Provided category normalized; top 10 by revenue + `Other`; otherwise keyword classifier + `Other`; mode stored in metadata | Current 11-category demo taxonomy preserved via explicit demo mapping |
| D4 | Supported currencies and default margin sourcing | Currency code/symbol from a fixed list (GBP, USD, EUR, AUD, CAD, INR, etc.) stored per workspace; default margin 35% editable per workspace; math in source currency | Formatting only — no FX conversion in Phase 1 |
| D5 | PDF generation approach | Server-side ReportLab (add pinned dependency) or equivalent non-browser generator; if dependency freeze is required, print-optimised HTML report as fallback | Must be decided in M0 so `requirements.txt` and PDF tests are stable |
| D6 | Job execution/concurrency/atomic publish | Subprocess runner, one active job per workspace, global concurrency 1, versioned staging with atomic swap, keep last 2 versions, restart marks interrupted jobs failed | Fits local-first constraint; Phase 2 can swap in a durable queue without changing API shape |
| D7 | Upload limits/retention and accepted Excel formats | 100 MB, 2,000,000 rows, 80 columns; CSV/XLSX/XLS first/chosen sheet; staging expires 24h; original deleted after canonical normalization; drop unmapped PII | Confirm business need for bigger files before raising |
| D8 | Local-only security boundary for Phase 1 | No auth/roles; workspace is a partition key not a security boundary; documented local/single-user only; Phase 2 adds accounts/auth/TLS before public customer-data use | Prevents false expectations and unsafe public deployment |
| D9 | Segment labels for adaptive `k` | Preserve demo's five labels; for other k map clusters to a documented label/action pool using deterministic RFM rules | Needed for cards/actions to make sense across datasets |
| D10 | Segment/k and forecast threshold exceptions | Fail closed to "unavailable with reason" rather than showing low-quality estimates, except where §4.4 specifies a shorter window with a warning | Protects trust in the product |

---

## 12. Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Generic data violates hidden assumptions (currency, returns, date order, category, long format vs one row per line) | Wrong numbers or pipeline crash | Explicit data contract + validator; fixtures for edge cases; surface quality counters; fail closed on invalid files |
| Very large uploads or heavy training block/slow the API | Poor UX, timeouts, OOM | Size/row caps, subprocess jobs, concurrency 1, progress polling, clear limits, timeout/cleanup |
| Cross-workspace leakage via caches/paths/assistant/explorer | Serious trust/security bug | Versioned resolver/cache keys, parameter passed everywhere, explicit two-workspace isolation tests including captured assistant prompts |
| Failed rerun corrupts an existing workspace | Loss of usable analysis | Stage in versioned dir, atomic publish on success, keep previous active version |
| Data privacy (uploaded customer IDs/PII) | Compliance/trust harm | PII-minimising mapping, drop unmapped columns, delete originals, gitignore workspace data, local-only boundary until Phase 2 |
| Frontend complexity/wizard regressions | Broken demo or mobile layout | Demo path untouched by default; wizard separate modal/route; typed API; responsive browser QA; existing smoke remains |
| PDF/report dependency adds weight or fonts licensing | Supply-chain/licensing issue | Prefer embedded/system CJK-safe font plan; pin dependency; if blocked use print-ready HTML fallback (D5) |
| Scope creep toward Phase 2/3 | Phase 1 never ships | Strict out-of-scope list; milestones with exit criteria; decisions locked in M0 |
| Jobs lost on server restart | User retries | Explicit failed state + retry; atomic versions; documented single-node limitation replaced in Phase 2 |

---

## 13. Definition of done

Phase 1 is complete when all of the following are demonstrably true:

1. **Demo unchanged:** default `demo` workspace reproduces baseline UCI headline metrics/rows and
   existing 24 smoke checks + build pass; calls without `workspace` behave as before.
2. **Own-data flow works:** a CSV and an XLSX export uploaded through the UI (mapping → review →
   run → ready) produce a usable workspace with all supported pages populated from its artifacts.
3. **Samples work:** at least two tracked synthetic sample datasets can be seeded and analysed
   end-to-end without an upload.
4. **Validation is clear:** malformed/unsupported/too-sparse files are rejected or flagged with
   human-readable reasons and row-level counts; no silent empty charts.
5. **Adaptive behaviour verified:** currency/margin/horizon config, category fallback, derived
   cutoff windows, and graceful disabling of unavailable modules are covered by tests.
6. **Isolation proven:** two workspaces with different data show only their own KPIs, customers,
   simulator inputs, assistant prompts and exports; caches refresh on version change.
7. **Jobs are robust:** progress visible and resumable after reload; failure/retry works; restart
   marks interrupted jobs failed; failed rerun retains the previous ready version.
8. **Exports work:** forecast, segments, customers, targets and scenario CSVs plus management PDF
   download successfully and match the active workspace/version and UI numbers.
9. **Assistant grounded per workspace:** replies cite that workspace's actual numbers/modules and
   never leak another workspace; provider/model still hidden in the UI.
10. **Security/privacy controls:** upload limits/allow-list/path sanitisation enforced; unmapped
    columns not persisted; staged originals cleaned up; delete removes workspace files; demo cannot
    be deleted; workspace data git-ignored.
11. **Quality gates:** new automated unit/integration/API tests pass; frontend build passes; browser
    QA desktop + mobile passes with zero console errors and no horizontal overflow; existing QA
    checklist passes.
12. **Docs/runbook updated:** handbook (requirements, architecture, API, data contract, workspace
    storage), runbook (backups, cleanup, troubleshooting new states), status, README and screenshots
    are updated for the shipped implementation.
13. **Released:** changes committed and pushed to `origin main`; remote SHA verified.

---

## 14. After Phase 1 (directional, not specified here)

- **Phase 2:** accounts/auth/workspaces per team, roles, public read-only share links, white-label
  report branding, scheduled connectors and data refresh, workspace-level AI keys/credits and
  streaming replies, durable queue/storage/backups, public-hosting hardening.
- **Phase 3:** opt-in anonymised benchmarks with k-anonymity, marketing/inventory integrations,
  public API/webhooks, model monitoring and scheduled retraining.

Any Phase 2/3 work requires its own specification and security review; nothing in this document
authorises exposing uploaded customer data publicly under Phase 1's local-only boundary.
