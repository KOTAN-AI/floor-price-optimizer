# KOTAN.ai — Price-Floor Optimization for Publishers & SSPs

A working MVP demo of a floor-pricing and yield-optimisation platform for publishers, SSPs and ad-tech
monetisation teams. A team loads its own auction data, sees how floors affect fill rate, CPM and revenue
per opportunity, gets a recommended floor under explicit constraints, and plans a controlled experiment
to validate it.

> **The proposition:** we provide the data infrastructure, optimisation algorithms, experimentation
> framework and decision-serving infrastructure. Publishers and SSPs bring their auction data and define
> their own monetisation objectives and constraints.

This is a **demo**. It has no real authentication, connects to no live auction system and changes no
real floors. See [What is and is not production-ready](#what-is-functional-and-what-is-not).

KOTAN.ai is **open source** under the [GNU AGPL-3.0](LICENSE), maintained by KOTAN AI.

* **Try it:** run it locally in a few minutes (below), or ask for access to the
  [hosted demo](#hosted-demo).
* **Use it on your own data:** we run floor analyses and pilots for publishers and SSPs, and offer
  hosting, integration and commercial licences. Contact **contact@kotan.ai**.
* **Contribute:** see [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Quick start

Requirements: **Python 3.11+** (tested on 3.13) and **Node.js 20.19+** (tested on 22). No Docker, no
cloud services, no API keys. Runtime needs no network access.

### 1. Backend (FastAPI, port 8000)

```bash
git clone https://github.com/kotan-ai/floor-price-optimizer.git
cd floor-price-optimizer/backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload --port 8000
```

On Windows use `.venv\Scripts\pip` and `.venv\Scripts\uvicorn`.

The interactive API documentation is at <http://localhost:8000/docs>. It loads Swagger UI assets from a
CDN; the raw spec at <http://localhost:8000/openapi.json> works offline.

### 2. Frontend (React + Vite, port 5173)

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. The dev server proxies `/api/v1`, `/health`, `/docs` and `/openapi.json` to
the backend on port 8000. To use another backend address, set `YI_API_URL=http://host:port` before
`npm run dev`.

### 3. Load demo data

Click **Load demo data** on the Overview page. Or use the API:

```bash
curl -X POST http://localhost:8000/api/v1/datasets/synthetic -H 'Content-Type: application/json' -d '{}'
```

This generates 120,000 demo auctions (fixed seed 7) in about two seconds. To demo the upload
workflow, upload `examples/example_auction_log.csv`, or `examples/example_auction_log_with_errors.csv`
to show validation errors. Both are generated, illustrative data. Regenerate them with
`cd backend && PYTHONPATH=. .venv/bin/python scripts/make_example_csvs.py`.

### 4. Run the tests

```bash
cd backend && .venv/bin/pytest            # 75 tests: ingestion, metrics, replay, policy, models, experiments, API
cd frontend && npm test                    # 11 tests: upload, filters, simulator controls, data-source labels
cd frontend && npm run typecheck           # TypeScript strict mode
cd frontend && npm run build               # production bundle in frontend/dist
```

### Hosted demo

A hosted demo runs at <https://kotan-demo.fly.dev>. It is password-protected: email contact@kotan.ai
for access.

> [!WARNING]
> **The hosted demo is a shared workspace. Do not upload real or confidential data to it.** Everyone
> signed in sees the same datasets, models, experiments and policies, including anything other
> visitors upload. Everything is wiped whenever the demo restarts. To try KOTAN.ai on your own auction
> logs, run it locally, or contact us about a private pilot.

### Deploying your own (Fly.io)

The demo runs as a single container (`Dockerfile`, `fly.toml`): FastAPI serves the API and the built
frontend, demo data is generated at startup, and an optional shared password (`KOTAN_DEMO_PASSWORD`,
stored as a Fly secret) gates every page and API call. Change `app` in `fly.toml` to your own app name.

```bash
fly deploy --ha=false                                     # ship a new version (keep exactly one machine)
fly secrets set KOTAN_DEMO_PASSWORD='…' --app kotan-demo  # change the password (signs everyone out)
fly apps restart kotan-demo                                # reset to fresh demo data
fly logs --app kotan-demo                                  # live logs
```

Everything visitors create (uploads, models, experiments, policies) lives on the machine's disk and is
wiped on every restart or deploy. All signed-in visitors share one workspace. Sign out at `/logout`.

### Troubleshooting

| Symptom | Fix |
|---|---|
| UI shows "Cannot reach the API. Is the backend running on port 8000?" | Start the backend (step 1). Check `curl localhost:8000/health`. |
| `Address already in use` on 8000 or 5173 | Stop the other process, or run uvicorn with `--port 8001` and start the frontend with `YI_API_URL=http://127.0.0.1:8001 npm run dev`. |
| `ModuleNotFoundError: app` when running a script | Run from `backend/` with `PYTHONPATH=.`. |
| Upload rejected with "Unsupported file type" | Export as `.csv`, `.tsv` or `.txt`. Excel files are not read. |
| Upload larger than 50 MB | Upload a sample, or raise the limit with `YI_MAX_UPLOAD_MB=200`. |
| Start over with a clean state | Stop the backend and delete `backend/.data/`. |
| `/docs` page is blank offline | Swagger UI loads from a CDN. Use `/openapi.json` or the API & Integration page. |

### Configuration (environment variables, all optional)

| Variable | Default | Meaning |
|---|---|---|
| `YI_DATA_DIR` | `backend/.data` | SQLite metadata, Parquet datasets, model artifacts |
| `YI_DEMO_MODE` | `true` | Requests without an API key act as the `demo` tenant. **Not authentication.** |
| `YI_API_KEYS` | *(empty)* | `key1:tenant1,key2:tenant2`, used to demonstrate tenant isolation |
| `YI_MAX_UPLOAD_MB` | `50` | Upload size limit |
| `YI_DECISION_TIMEOUT_MS` | `25` | Budget for a floor-decision lookup before falling back |
| `YI_CORS_ORIGINS` | `http://localhost:5173,…` | Allowed browser origins |

---

## The product

| Section | What it does |
|---|---|
| **Overview** | Dashboard KPIs (opportunities, fill rate, average winning CPM, RPM, bids per auction, no-fill rate), trends, floor distribution, placements, and the analyses the data supports. |
| **Auction Data** | Generate demo data (configurable). Upload CSV → column profile and preview → granularity → column mapping → unit and auction-rule declarations → validation report → import. Shows capability matrix and field provenance. |
| **Inventory Intelligence** | Group by any dimension (plus floor band, day of week, hour). Filters, date range, sortable segments, descriptive flags (low fill / high price, low participation, insufficient observations…) and drill-down. |
| **Floor Simulator** | Segment, current floor, candidate range, objective, constraints and method. Evaluates every candidate, shows RPM and fill curves, the recommendation with its reason, rejected alternatives, a reconciliation check and assumptions. |
| **Model Lab** | Trains fill-probability and conditional-price models with a chronological holdout. Compares a statistical baseline with gradient-boosted trees. Shows real validation metrics, calibration, segment-level evaluation and features. |
| **Experiments** | Configures control vs treatment (default 5% treatment), with power analysis and duration estimate. Runs a simulated experiment on historical bids with hash randomisation, sample-ratio check, Welch test and guardrail monitoring with simulated rollback. Also analyses experiments recorded in the data. |
| **API & Integration** | Live endpoint list from OpenAPI, floor-decision endpoint with measured latency and safe fallback, policy activation / pause / rollback (demo-only), integration requirements and security notes. |

Every result carries a data-source label: **Demo data**, **Uploaded historical data**, **Simulated
scenario**, **Model prediction**, **Simulated experiment** or **Observed records**.

## Metric definitions and units

All prices are stored as **CPM in the dataset currency** (per 1,000 impressions). Revenue is stored in
**currency units per event**. Source units are converted once, at import.

* Fill rate = filled opportunities ÷ eligible opportunities
* Average winning CPM = mean price paid per filled impression (CPM)
* RPM (revenue per 1,000 opportunities) = total revenue ÷ opportunities × 1,000 = fill rate × average winning CPM
* The optimisation objective is always RPM, never CPM alone.

A metric whose inputs are missing is shown as unavailable (—), never as zero.

## What is functional, and what is not

**Functional with the demo dataset — all seven demo steps work end to end:** data loading;
dashboard; segmentation and filters; bid-replay simulation with confidence intervals; three objectives
and the policy engine; model training and evaluation; experiment design, simulation, guardrails and
rollback; observed-experiment analysis; policies and the decision endpoint; tenant-isolated API.

**Demo data (synthetic):** the demo dataset and the example CSVs. They come from a documented generative model
(`backend/app/domain/synthetic.py`). Every number they produce is an illustrative scenario, not a
customer result and not evidence of revenue lift.

**Requires real publisher or SSP data:** any statement about a real customer's revenue, fill or
optimal floors. Model accuracy on real traffic. Bidder response to floor changes, which only a live
randomised experiment can measure.

**Not production-ready:**
* No authentication. Demo mode maps unauthenticated requests to one tenant.
* Single-process local storage (SQLite + Parquet).
* Synchronous model training.
* No live auction integration.
* Experiments are simulated only.
* No FX conversion.
* Light mode only.

See [docs/architecture.md](docs/architecture.md#path-to-production).

## Documentation

* [docs/architecture.md](docs/architecture.md) — components, data flow, multi-tenancy, path to production
* [docs/data-schema.md](docs/data-schema.md) — canonical schema, granularities, capabilities
* [docs/modeling.md](docs/modeling.md) — features, validation, metrics, model selection
* [docs/simulation-limitations.md](docs/simulation-limitations.md) — what replay and models can and cannot tell you
* [docs/api.md](docs/api.md) — endpoints and examples
* [docs/demo-script.md](docs/demo-script.md) — 10–12 minute customer walkthrough
* [docs/DECISIONS.md](docs/DECISIONS.md) — architectural decision record
* [CHANGELOG.md](CHANGELOG.md)

## License and trademarks

Copyright © 2026 KOTAN AI.

KOTAN.ai is free software: you can redistribute it and/or modify it under the terms of the
[GNU Affero General Public License v3.0](LICENSE). It is distributed WITHOUT ANY WARRANTY. If you run a
modified version as a network service, the AGPL requires you to offer its source code to that
service's users.

Need different terms, for example to embed KOTAN.ai in a proprietary product? Commercial licences are
available: contact@kotan.ai.

"KOTAN", "KOTAN.ai" and the KOTAN.ai logo are trademarks of KOTAN AI and are not covered by the code
license. See [TRADEMARKS.md](TRADEMARKS.md).

Contributions are accepted under the [Contributor License Agreement](CLA.md), and everyone taking part
follows the [Code of Conduct](CODE_OF_CONDUCT.md). Report security issues privately as described in
[SECURITY.md](SECURITY.md).
