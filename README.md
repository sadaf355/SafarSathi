# SafarSathi

**Graph-based travel disruption propagation and deterministic recovery planner.**

[![CI](https://github.com/sadaf355/SafarSathi/actions/workflows/ci.yml/badge.svg)](https://github.com/sadaf355/SafarSathi/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![TypeScript 5.5](https://img.shields.io/badge/TypeScript-5.5-3178C6?logo=typescript&logoColor=white)
![React 18](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![FastAPI](https://img.shields.io/badge/FastAPI-0.135-009688?logo=fastapi&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green)

**Live Demo:** <https://safar-sathi-swart.vercel.app>  
> Note: The backend runs on a free-tier Render instance and may take about a minute to wake after sitting idle. Use **Continue as Demo Traveler** on the login screen to explore immediately.

![SafarSathi interactive recovery walkthrough](demo/demo.gif)

## Why SafarSathi Exists

A delayed flight rarely stays a flight problem—missed buffers break transfers, shift hotel check-ins, and ruin timed activities downstream. Instead of resetting an entire trip or flagging everything red, SafarSathi models a trip as a typed dependency DAG so travelers see what actually broke and compare ranked recovery plans in seconds.

- **Directed dependency graph:** Models flights, transfers, hotels, and activities with explicit `hard` and `soft` buffer constraints.
- **Deterministic cascade engine:** Computes exact status (`healthy`, `delayed`, `at-risk`, `broken`, `cancelled`) and shifted timestamps across the trip calendar.
- **Stacked disruption handling:** Supports layering a second disruption onto an unresolved first one and resolving both in order.
- **Multi-criteria plan ranking:** Scores candidate recoveries on net cost, time saved, bookings preserved, residual risk, and comfort weights controlled by UI sliders.
- **Grounded assistant & heuristic extraction:** Parses free-text or voice disruption reports and answers questions directly from engine state without letting any model auto-apply changes.
- **Before / After comparison & `.ics` export:** Shows node-by-node timing and cost deltas before confirmation, and exports the updated schedule to calendar (`.ics`).
- **One-click demo & authenticated accounts:** Supports an instant shared demo session alongside isolated bcrypt/HMAC-authenticated traveler accounts.

## How It Works

```mermaid
flowchart LR
    Input["Disruption Input (UI / Free Text)"] --> Graph["GraphEngine (Topological Sort + Cycle Check)"]
    Graph --> Prop["PropagationEngine (Buffer + Rule Walk)"]
    Prop --> Recovery["RecoveryEngine (Bounded Provider Search)"]
    Recovery --> Rank["ScoringEngine (Min-Max + Preference Weights)"]
    Rank --> Apply["Traveler Confirmation -> Updated Trip + .ics"]
```

For each booking visited in topological order, `PropagationEngine` evaluates every incoming dependency edge and keeps the worst resulting status:

| Edge Type | When Buffer Fails (`gap < min_buffer`) | When Upstream Is `broken` / `cancelled` | Typical Use |
| :--- | :--- | :--- | :--- |
| **`hard`** | Downstream becomes `broken` immediately | Downstream becomes `broken` immediately | Flight connections, non-transferable legs |
| **`soft`** | `flexible` shifts to `delayed`; inflexible becomes `at-risk` | Becomes `at-risk` only if scheduled within `24h` (`UNCERTAINTY_WINDOW_HOURS`); later bookings stay `healthy` | Transfers, hotels, activities |

## Verified Results

| Check / Benchmark | Measured Result | Source |
| :--- | :--- | :--- |
| Backend test suite | `790` passed, `4` skipped (Postgres-only), `1` xfailed | `cd backend && pytest app/tests -q` |
| Frontend unit & UI suite | `339` passed across `70` test files (`typecheck`, `lint`, `build` clean) | `cd frontend && npm test` |
| E2E & accessibility (`@axe-core/playwright`) | `2` desktop + `2` mobile (`375x812`) flows passing; zero violations on the pages and dialogs those tests visit | `cd frontend && npx playwright test` |
| Propagation (`10` / `50` / `200` / `1,000` nodes) | Medians: `0.098 ms` / `0.364 ms` / `1.530 ms` / `9.239 ms` (`p95`: `0.162`–`11.649 ms`) | `backend/scripts/benchmark_report.py` (`20` runs, Intel i3-10110U, `3.84 GiB` RAM) |
| Seeded Ladakh recovery (`8` nodes, `3` plans) | Median `0.597 ms` (`p95`: `1.871 ms`) | `backend/scripts/benchmark_report.py` (`20` runs, same host) |
| Free-text extraction (`HELDOUT` set) | `17/20` (`85%`) type accuracy, `20/20` delay duration accuracy (measured once) | `backend/app/tests/data/extraction_cases.py` |

## Screenshots & Architecture

| Command Center | Dependency Graph | Impact Analysis |
| :---: | :---: | :---: |
| ![Command Center](frontend/src/assets/screenshots/01-command-center.webp) | ![Trip Graph](frontend/src/assets/screenshots/02-trip-graph.webp) | ![Impact Analysis](frontend/src/assets/screenshots/03-impact-analysis.webp) |

| Recovery Options | Before / After Diff | Risk & Assistant |
| :---: | :---: | :---: |
| ![Recovery Options](frontend/src/assets/screenshots/04-recovery-options.webp) | ![Before and After](frontend/src/assets/screenshots/05-before-after.webp) | ![Risk and AI Assistant](frontend/src/assets/screenshots/06-risk-ai.webp) |

```mermaid
flowchart LR
    FE["React 18 + TypeScript + Vite (Vercel)"] -->|HTTPS REST + Bearer HMAC| API["FastAPI + Uvicorn (Render Docker)"]
    API --> Engines["Propagation / Recovery / Scoring / Risk Engines"]
    API --> DB["PostgreSQL 16 via SQLAlchemy + Alembic (Neon)"]
    API -.->|Optional API Key| LLM["Anthropic SDK (Heuristic Fallback When Unset)"]
```

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React `18`, TypeScript `5.5`, Vite `5`, Tailwind CSS, React Flow, Three.js / React Three Fiber, Leaflet |
| **Backend** | Python `3.12`, FastAPI `0.135`, SQLAlchemy `2`, Alembic, SlowAPI, `anthropic` SDK `2.18` |
| **Database** | SQLite (local dev / Vitest & Playwright harness) and PostgreSQL `16` (`psycopg` v3 in CI & Neon) |
| **Testing & CI** | Pytest, Vitest, Testing Library, Playwright (`chromium` + `375x812` `mobile`), `axe-core`, GitHub Actions, Docker |

## Design Decisions & Trade-Offs

- **Acyclic DAG over unconstrained graphs:** `GraphEngine` rejects cycles up front (`400`) so topological traversal runs in deterministic $O(V + E)$ time without infinite cascades.
- **Deterministic ranking over opaque LLM sorting:** `ScoringEngine` normalizes metrics via min-max scaling and applies slider weights (`costVsSpeed`, `disruptionVsComfort`, and boolean priority boosts) strictly on the backend.
- **AI proposes, traveler disposes:** Free-text extraction and explanation assistants never mutate itinerary state directly; bookings change only after explicit confirmation through the deterministic recovery endpoint.
- **Simulated provider inventory:** Flight, hotel, transfer, and activity alternatives come from built-in deterministic provider adapters so tests, demos, and benchmarks stay reproducible offline.
- **In-memory per-process counters:** `SlowAPI` auth rate limits (`10/minute` login, `5/minute` registration) and daily AI call budgets live in process memory—appropriate for a single-instance deploy, though counters reset on restart.
- **Shared demo traveler + isolated accounts:** `SEED_DEMO_DATA=true` populates one demo account for frictionless evaluation alongside private user registration.

## Quick Start & Tests

**Backend:**
```bash
cd backend
python -m venv .venv && .\.venv\Scripts\activate   # or: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

**Frontend:**
```bash
cd frontend
npm ci
cp .env.example .env.local
npm run dev
```

**Verification & Benchmarks:**
```bash
cd backend && python -m pytest app/tests -q               # Backend suite (set POSTGRES_TEST_URL for Postgres tests)
cd backend && python scripts/benchmark_report.py          # Propagation & Ladakh recovery latency benchmarks
cd frontend && npm run typecheck && npm run lint && npm test && npm run build
cd frontend && npx playwright test --project=chromium     # Desktop E2E + axe-core
cd frontend && npx playwright test --project=mobile       # Mobile (375x812) E2E + layout/touch audit + axe-core
```

## Deploy

Configured cleanly across **Neon** (Postgres), **Render** (`render.yaml` Docker blueprint), and **Vercel** (`frontend/vercel.json`):

| Platform | Key Environment Variables | Notes |
| :--- | :--- | :--- |
| **Neon** | Postgres `16` connection URI | Copy pooled/direct URI into `DATABASE_URL` |
| **Render** | `ENVIRONMENT=production`, `DATABASE_URL`, `AUTH_SECRET`, `CORS_ORIGINS`, `REQUIRE_AUTHENTICATION=true`, `SEED_DEMO_DATA=true` | Non-dev startup fails closed if `AUTH_SECRET` stays default |
| **Vercel** | `VITE_API_BASE_URL` | Point to your Render service URL (Root Directory: `frontend`) |

## Honest Limitations & Roadmap

- **AI path defaults to deterministic fallbacks:** Unless `ANTHROPIC_API_KEY` is configured at runtime, assistant explanations and extraction fallbacks run deterministically; the live Anthropic API path was not exercised against an external key in CI.
- **Simulated provider inventory:** Disruption recovery candidates are generated from internal provider catalogs rather than live GDS/airline ticket inventories.
- **Cold starts & in-memory state:** Free-tier hosting sleeps when idle (~60s cold wake), and rate-limit/budget counters reset on restart.
- **Roadmap:** Persistent Redis-backed rate limits/budgets, Postgres-backed background alerting, and configurable webhook notifications for itinerary shifts.

## Author & License

Built by **Sadaf Shaikh** · Released under the [MIT License](LICENSE).
