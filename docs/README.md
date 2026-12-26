# RetailPulse Documentation

This folder is the portable handbook for **RetailPulse** — everything needed to understand,
run, test, deploy, troubleshoot and extend the project from any machine.

**Last reviewed:** 2026-12-26 · **Code baseline:** `86c6118` (`main`) plus the documentation commit.

## Start here

| If you need to… | Read |
| --- | --- |
| Understand the product, requirements, setup, architecture, models, API and maintenance | [Project Handbook](PROJECT_HANDBOOK.md) |
| Know what is done, what is not done, what is happening now and what comes next | [Status & Roadmap](STATUS.md) |
| Run, stop, rebuild, rotate keys, troubleshoot, back up or deploy the app | [Operations Runbook](RUNBOOK.md) |
| Build or review the approved next upgrade ("bring your own data") | [Phase 1 Specification](PHASE_1_SPEC.md) |
| See screenshots and the detailed model-results tables | [Root README](../README.md) |

## The project in 30 seconds

- **What it is:** RetailPulse is a retail analytics and decision-support dashboard. It turns
  transaction history into an overview, demand forecast, customer segments, churn risk, customer
  lifetime value (CLV), price elasticities, and two what-if simulators (pricing/promotions and
  campaign targeting), with an optional grounded AI assistant.
- **Who it is for today:** a single-retailer showcase, teaching reference and benchmark preview,
  built on the public **UCI Online Retail II** dataset (a UK online gift retailer, Dec 2009 – Dec 2011).
- **What is not built yet:** uploading another retailer's data, accounts, and multi-tenant hosting.
  That is **Phase 1**, approved and specified here, but **not implemented** as of the code baseline.
- **Stack:** FastAPI + pandas/NumPy + scikit-learn/LightGBM/XGBoost backend; React 18 + TypeScript +
  Vite + Recharts frontend; precomputed JSON/Parquet artifacts; optional Python-standard-library AI
  client configured by a local, git-ignored `.env`.
- **Run it:** `.\run.ps1` (or double-click `run.bat`) → <http://127.0.0.1:8000/>. See the handbook
  for requirements and manual (non-Windows) commands.
- **Verify it:** `backend/smoke_test.py` (24 API checks) and `npm run build`.

## Document map

| Document | Purpose | Update when |
| --- | --- | --- |
| [PROJECT_HANDBOOK.md](PROJECT_HANDBOOK.md) | Master reference: purpose, users, requirements, setup, configuration, architecture, data, models, API, frontend, QA, security, limitations, change recipes, glossary | Architecture, requirements, endpoints, model behaviour or setup changes |
| [STATUS.md](STATUS.md) | Point-in-time status: verified health, done / in progress / approved next / not started, decisions, known debt, open questions | Any release, decision or meaningful status change |
| [RUNBOOK.md](RUNBOOK.md) | Operator procedures: start/stop, health checks, rebuilds, AI-key handling, testing, troubleshooting, backups, deployment, rollback, upgrades | Operational commands or deployment model changes |
| [PHASE_1_SPEC.md](PHASE_1_SPEC.md) | Implementation brief and acceptance criteria for multi-dataset workspaces, uploads, column mapping, background jobs, exports and workspace-grounded assistant | Phase 1 decisions change or implementation begins |
| [../README.md](../README.md) | Public-facing project readme: screenshots, quick start, detailed model results, responsible-use notes | UI, screenshots, results or public setup changes |
| [../.env.example](../.env.example) | Template for the local AI configuration in `.env` | AI config keys or provider defaults change |

## Ground rules for anyone handling this repo

1. **Never commit `.env` or API keys.** `.env` is git-ignored; `.env.example` is the committed
   template. Do not paste keys into issues, logs, screenshots or documentation.
2. **`frontend/dist/` is committed.** After any frontend change run `npm run build` and commit the
   rebuilt `dist/` together with the source changes; the backend serves this build directly.
3. **Model results are produced files.** `data/processed/` and `backend/artifacts/` are tracked. If
   you change pipeline code, rerun `.\pipeline.ps1` and commit both code and regenerated artifacts
   (or explicitly document why they are unchanged).
4. **Restart the backend after a pipeline run.** The API caches artifacts in memory with
   `lru_cache`; a running server will keep serving the previous numbers until restarted.
5. **Change the docs with the code.** At minimum update [STATUS.md](STATUS.md) and any affected
   section of the handbook/runbook; retake affected screenshots in `docs/screenshots/` if the UI
   changed.
6. **Respect the responsible-use limits.** Elasticity, churn, CLV and campaign results are
   estimates, and the targeting simulator is an assumption-driven calculator, not an uplift model.

## Documentation conventions

- Paths are relative to the project root unless stated otherwise.
- Commands are PowerShell (Windows-first project); plain `python`/`npm` equivalents apply elsewhere.
- **Confirmed** means verified against code or a run. **Proposed / approved** means planned and not
  yet implemented — most importantly everything in [PHASE_1_SPEC.md](PHASE_1_SPEC.md).
- Verification results are stamped in [STATUS.md](STATUS.md) with a date and commit; always re-run
  the commands in the [Runbook](RUNBOOK.md) on the machine you are using.
