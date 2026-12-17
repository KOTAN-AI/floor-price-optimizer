# KOTAN Optimize

### Open-source floor price optimization for publishers and SSPs

[![Release](https://img.shields.io/github/v/release/KOTAN-AI/floor-price-optimizer)](https://github.com/KOTAN-AI/floor-price-optimizer/releases) [![CI](https://github.com/KOTAN-AI/floor-price-optimizer/actions/workflows/ci.yml/badge.svg)](https://github.com/KOTAN-AI/floor-price-optimizer/actions/workflows/ci.yml) [![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue.svg)](LICENSE)

KOTAN Optimize is a free, open-source application that helps publishers, supply-side platforms (SSPs) and programmatic monetization teams identify data-driven floor pricing opportunities using their historical auction data.

Evaluate alternative floor prices, understand the relationship between revenue, CPM and fill rate, and generate recommendations aligned with your monetization objectives and constraints.

KOTAN Optimize runs locally in your own environment. You retain control of your auction data, analytical models and pricing decisions.

**Your data. Your infrastructure. Your decisions.**

- [Get started](#quick-start) | [Privacy and security](#data-privacy-and-security) | [Capabilities](#product-capabilities) | [Documentation](#documentation) | [Support](#support-and-contributing)

## Key benefits

- Analyze auction performance across inventory segments, including dimensions supported by your data.
- Evaluate candidate floor prices against revenue per thousand opportunities (RPM), fill rate and other defined constraints.
- Compare pricing scenarios and understand why a recommendation was selected.
- Train and evaluate predictive models on your selected historical dataset.
- Plan controlled experiments to validate pricing recommendations before applying them to live inventory.
- Keep pricing implementation under publisher or SSP control.

**KOTAN Optimize does not connect to live auction systems or automatically change floor prices.** It does not require ad server credentials, SSP account credentials, a KOTAN.ai account or third-party AI API keys for standard local analysis.

## Data privacy and security

### Local processing by design

- The standard local application processes imported auction data, simulation results and predictive models within your own environment.
- Uploaded data and generated artifacts are stored locally. The application does not require you to submit auction logs to KOTAN.ai to perform local analysis.
- Models are trained on individual datasets; the application does not combine publisher datasets into a shared training dataset.
- An internet connection is normally needed to download the software and install its dependencies. Core analytical functions are designed to work without internet access after installation. The interactive API documentation loads interface assets from a CDN.
- Sharing data or findings with KOTAN.ai is not a requirement for using the open-source application.

> [!IMPORTANT]
> The current local setup is intended for a trusted, single-user environment. The default configuration does not authenticate individual users. Keep the frontend and backend restricted to localhost; do not expose the application to a public or shared network. Access from other users or processes on the same machine must be controlled by your operating system. Shared or production deployments require additional authentication, authorization and infrastructure security controls.

### Responsible data handling

- Use a trusted workstation or isolated environment and a standard, non-administrator user account for the application.
- Import only data that your organization is authorized to process. Remove unnecessary personal information, user identifiers and other sensitive fields before importing.
- Use operating-system or volume-level encryption and restrict access to the application data directory. The application does not implement encryption at rest.
- Use trusted software releases and follow your organization's dependency review and vulnerability management policies.
- Do not load or replace local model artifacts with files obtained from untrusted sources.

See [SECURITY.md](SECURITY.md) for the security policy and private vulnerability-reporting process.

## How it works

```mermaid
flowchart TD
    A[Historical auction data] --> B[Import, mapping and validation]
    B --> C[Local datasets and inventory analysis]
    C --> D[Floor simulation and predictive modeling]
    D --> E[Recommendations and experiment planning]
    E --> F[Publisher reviews and decides]
```

Data ingestion, storage, analysis, model training and recommendation generation take place in the local application environment when the standard local setup is used. Recommendations are not automatically applied to advertising platforms.

---

## Quick start

Requirements: **Python 3.11+** (tested on 3.13) and **Node.js 20.19+** (tested on 22). No Docker, no
cloud services, no API keys. Core analytical functionality needs no network access after installation. See the API documentation note below. The installation commands download dependencies.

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

### 3. Load synthetic sample data

Click **Load demo data** on the Overview page (the current interface label for the synthetic sample dataset). Or use the API:

```bash
curl -X POST http://localhost:8000/api/v1/datasets/synthetic -H 'Content-Type: application/json' -d '{}'
```

This generates 120,000 synthetic auctions (fixed seed 7). To explore the upload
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

### Hosted evaluation environment

A hosted evaluation environment is available at <https://kotan-demo.fly.dev>. It is password-protected: email contact@kotan.ai
for access.

> [!WARNING]
> **Use synthetic or non-sensitive sample data only. Do not upload real, personal or confidential data to the hosted evaluation environment.** Everyone signed in shares access to the workspace, including datasets, models, experiments and policies created by other visitors. The shared password is not individual user authentication. Workspace contents may be lost on restart or redeployment. To analyze your own auction logs, run KOTAN Optimize locally or contact us about a private pilot.

### Deploying your own (Fly.io)

The hosted evaluation configuration runs as a single container (`Dockerfile`, `fly.toml`): FastAPI serves the API and the built frontend, synthetic data is generated at startup when the workspace is empty, and an optional shared password (`KOTAN_DEMO_PASSWORD`, stored as a Fly secret) provides shared access control for the application. Change `app` in `fly.toml` to your own app name.

This configuration is intended for evaluation using synthetic data, not for shared processing of confidential publisher data. Configure the shared password before making the service accessible and do not treat it as individual user authentication.

```bash
fly deploy --ha=false                                     # ship a new version (keep exactly one machine)
fly secrets set KOTAN_DEMO_PASSWORD='…' --app kotan-demo  # change the password (signs everyone out)
fly apps restart kotan-demo                                # reset to fresh demo data
fly logs --app kotan-demo                                  # live logs
```

Everything visitors create (uploads, models, experiments, policies) lives on the machine's local disk. The workspace is not intended for durable storage; contents may be lost on restart or deploy. All signed-in visitors share one workspace. Sign out at `/logout`.

### Troubleshooting

| Symptom | Fix |
|---|---|
| UI shows "Cannot reach the API. Is the backend running on port 8000?" | Start the backend (step 1). Check `curl localhost:8000/health`. |
| `Address already in use` on 8000 or 5173 | Stop the other process, or run uvicorn with `--port 8001` and start the frontend with `YI_API_URL=http://127.0.0.1:8001 npm run dev`. |
| `ModuleNotFoundError: app` when running a script | Run from `backend/` with `PYTHONPATH=.`. |
| Upload rejected with "Unsupported file type" | Export as `.csv`, `.tsv` or `.txt`. Excel files are not read. |
| Upload larger than 50 MB | Upload a sample, or raise the limit with `YI_MAX_UPLOAD_MB=200`. |
| Start over with a clean state | Stop the backend and delete `backend/.data/`. This removes the default workspace; export or retain anything you need first. |
| `/docs` page is blank offline | Swagger UI loads from a CDN. Use `/openapi.json` or the API & Integration page. |

### Configuration (environment variables, all optional)

| Variable | Default | Meaning |
|---|---|---|
| `YI_DATA_DIR` | `backend/.data` | SQLite metadata, Parquet datasets, model artifacts |
| `YI_DEMO_MODE` | `true` | Requests without an API key act as the `demo` tenant. **Not authentication.** |
| `YI_API_KEYS` | *(empty)* | `key1:tenant1,key2:tenant2`, static API key-to-tenant mapping; not a full identity and access management system |
| `YI_MAX_UPLOAD_MB` | `50` | Upload size limit |
| `YI_DECISION_TIMEOUT_MS` | `25` | Budget for a floor-decision lookup before falling back |
| `YI_CORS_ORIGINS` | `http://localhost:5173,…` | Allowed browser origins |

---

## Product capabilities

| Section | What it does |
|---|---|
| **Overview** | Dashboard KPIs (opportunities, fill rate, average winning CPM, RPM, bids per auction, no-fill rate), trends, floor distribution, placements, and the analyses the data supports. |
| **Auction Data** | Generate synthetic sample auction data (configurable). Upload CSV → column profile and preview → granularity → column mapping → unit and auction-rule declarations → validation report → import. Shows capability matrix and field provenance. |
| **Inventory Intelligence** | Group by any dimension (plus floor band, day of week, hour). Filters, date range, sortable segments, descriptive flags (low fill / high price, low participation, insufficient observations…) and drill-down. |
| **Floor Simulator** | Segment, current floor, candidate range, objective, constraints and method. Evaluates every candidate, shows RPM and fill curves, the recommendation with its reason, rejected alternatives, a reconciliation check and assumptions. |
| **Model Lab** | Trains fill-probability and conditional-price models with a chronological holdout. Compares a statistical baseline with gradient-boosted trees. Shows dataset-specific validation metrics, calibration, segment-level evaluation and features. |
| **Experiments** | Configures control vs treatment (default 5% treatment), with power analysis and duration estimate. Runs a simulated experiment on historical bids with hash randomisation, sample-ratio check, Welch test and guardrail monitoring with simulated rollback. Also analyses experiments recorded in the data. |
| **API & Integration** | Live endpoint list from OpenAPI, floor-decision endpoint with measured latency and safe fallback, local policy activation / pause / rollback (no external floor changes), integration requirements and security notes. |

Results carry data-source labels to distinguish synthetic sample data (currently labeled **Demo data** in the interface), **Uploaded historical data**, **Simulated scenario**, **Model prediction**, **Simulated experiment** and **Observed records**. These distinctions help users interpret results appropriately.

## Metric definitions and units

All prices are stored as **CPM in the dataset currency** (per 1,000 impressions). Revenue is stored in
**currency units per event**. Source units are converted once, at import.

* Fill rate = filled opportunities ÷ eligible opportunities
* Average winning CPM = mean price paid per filled impression (CPM)
* RPM (revenue per 1,000 opportunities) = total revenue ÷ opportunities × 1,000 = fill rate × average winning CPM
* The optimisation objective is always RPM, never CPM alone.

A metric whose inputs are missing is shown as unavailable, never as zero. RPM measures revenue per thousand eligible opportunities, not revenue per thousand page views. Data in different currencies must be standardized before combining or comparing financial results; automatic FX conversion is not included.

## Using your own historical auction data

KOTAN Optimize accepts CSV, TSV and TXT auction-log files. The import workflow profiles columns, helps map source fields to the canonical schema, validates data and identifies which analyses your dataset can support. Excel files must first be exported to a supported format.

1. Run the application locally using the Quick Start instructions.
2. Open **Auction Data** and select a file to inspect.
3. Review the suggested column mappings, granularity, price units, currency and auction rules.
4. Review validation findings and resolve errors before importing.
5. Explore **Overview**, **Inventory Intelligence** and **Floor Simulator** to identify and assess pricing opportunities.
6. Where supported, use **Model Lab** and **Experiments** to evaluate predictive models and plan validation.

The default local upload limit is 50 MB. Start with a representative sample if your logs are large. Available analyses depend on the fields, granularity, bid coverage and quality of the imported dataset. See the [data schema](docs/data-schema.md) for requirements and the [simulation methodology](docs/simulation-limitations.md) for limitations.

## Data storage, retention and removal

The default storage location is `backend/.data/`. If `YI_DATA_DIR` is configured, the application uses that location instead.

| Data | Storage and retention |
|---|---|
| Original upload | A temporary copy is stored during inspection. A successful import removes this copy; abandoned or unsuccessful imports may leave temporary files behind. |
| Imported auction datasets | Parquet files stored locally, with associated metadata in SQLite. |
| Trained models | Locally generated model artifacts; treat these as trusted application files. |
| Experiments and pricing policies | Stored locally alongside dataset and model records. |

To remove an imported dataset, use the dataset deletion control. It is intended to remove the dataset and associated model, experiment and policy records. Verify that the corresponding files have been removed if deletion is required by your organization's data handling policy.

To remove the entire local workspace, stop both application processes, preserve any files you need, and remove `backend/.data/` (or your configured `YI_DATA_DIR`). To uninstall the source installation completely, stop both processes and remove the cloned application directory, including its Python virtual environment and Node.js dependencies. Remove a custom data directory separately if you no longer need it.

These actions are irreversible through the application. They do not constitute certified secure erasure and cannot remove copies held in backups, synchronized folders, original source files or external systems. Follow your organization's retention and secure disposal procedures.

## Analytical methodology and validation

KOTAN Optimize uses supported historical auction records to evaluate floor pricing scenarios under explicit objectives and constraints.

- **Auction replay:** estimates alternative outcomes using available recorded bids and declared auction rules. Where supported, it includes confidence intervals and reconciliation against recorded auction outcomes.
- **Predictive models:** evaluate fill probability and conditional pricing within the supported observed range, using chronological holdout validation and dataset-specific metrics.
- **Experiment planning:** estimates sample size and duration, supports simulated experiments and guardrail monitoring, and analyzes recorded experimental results when the required fields are available.

Historical auction replay assumes that recorded bids would remain unchanged under a different floor. It cannot fully capture changes in bidder response, participation or bid shading. Incomplete below-floor bid logging can prevent reliable evaluation of lower floors. The application identifies unsupported scenarios rather than treating missing information as observed data.

Synthetic sample datasets and example files are generated for illustration and functional evaluation. They do not represent customer observations or evidence of revenue uplift. Predictive estimates and simulated experiments are decision-support tools, not guarantees of future revenue performance.

Review recommendations in the context of your revenue objectives, fill-rate constraints and data quality. Validate proposed floor changes through appropriately designed controlled live experiments before applying them at scale. See [simulation limitations](docs/simulation-limitations.md) and [modeling methodology](docs/modeling.md).

## Deployment scope

The current release is intended for local historical auction analysis, pricing recommendations and experiment planning. It includes a documented REST API and locally evaluated floor policies.

| Capability | Current scope |
|---|---|
| Local historical analysis | Supported with eligible datasets. |
| Live auction connectivity and automated floor implementation | Not included. |
| Experiments | Historical simulation and analysis of recorded experiments; no live experiment execution. |
| User access controls | Single-user local mode by default; optional static API keys and shared hosted evaluation access controls. |
| Shared production deployment | Requires additional authentication, authorization, workspace isolation, transport security, data protection and operational controls. |
| Storage and model training | Local SQLite and Parquet storage; synchronous model training. |
| Currency conversion | No automated FX conversion; use consistent currency units. |

For architecture and requirements for additional deployment models, see [docs/architecture.md](docs/architecture.md#path-to-production).

## Frequently asked questions

**Will KOTAN Optimize change the floors on my ad server or SSP?**  
No. It generates recommendations and evaluates local policies. Implementing any recommendation in a live advertising system remains your decision.

**Do I have to share my auction logs with KOTAN.ai?**  
No. The standard local application does not require submitting auction data or analytical results to KOTAN.ai.

**Do I need an AI API key or an advertising platform account?**  
No. Local analysis and model training do not require external AI services or advertising platform credentials.

**Can I evaluate the application without using my own data?**  
Yes. Generate a reproducible synthetic dataset in the application or use the included example files. Use only synthetic or non-sensitive sample data in the hosted evaluation environment.

**Do higher floor prices always increase revenue?**  
No. Higher floors can reduce fill and change buyer behavior. Optimize evaluates estimated RPM alongside constraints and recommends options supported by the available data. Validate results through controlled live testing.

**Do I need every bid to use Optimize?**  
Not for every analysis. Reporting and simulation capabilities depend on your dataset's granularity and available fields. Some floor-price scenarios require detailed bid records and known auction rules. The application's capability information identifies which analyses are supported.

**Is an increase in RPM guaranteed?**  
No. Estimates depend on the quality and representativeness of the data, auction assumptions and model validity.

**Can I run Optimize on a shared server?**  
Not with confidential publisher data using the default local or shared evaluation configuration. Additional security and deployment controls are required.

**Is KOTAN Optimize free?**  
Yes. The source code is available under the [GNU AGPL-3.0 license](LICENSE). Commercial licenses, private pilots, hosting and integration services are available directly from KOTAN.ai.

## Testing and releases

The repository includes automated backend and frontend tests, TypeScript type checking, frontend build validation and a container build workflow. These checks validate covered functionality but are not a substitute for a security audit or review of your organization's deployment environment.

- [Release history](https://github.com/KOTAN-AI/floor-price-optimizer/releases)
- [Automated CI results](https://github.com/KOTAN-AI/floor-price-optimizer/actions/workflows/ci.yml)
- [Changelog](CHANGELOG.md)

## Documentation

* [docs/architecture.md](docs/architecture.md) — components, data flow, multi-tenancy, path to production
* [docs/data-schema.md](docs/data-schema.md) — canonical schema, granularities, capabilities
* [docs/modeling.md](docs/modeling.md) — features, validation, metrics, model selection
* [docs/simulation-limitations.md](docs/simulation-limitations.md) — what replay and models can and cannot tell you
* [docs/api.md](docs/api.md) — endpoints and examples
* [docs/demo-script.md](docs/demo-script.md) — 10–12 minute customer walkthrough
* [docs/DECISIONS.md](docs/DECISIONS.md) — architectural decision record
* [CHANGELOG.md](CHANGELOG.md)

## Support and contributing

KOTAN Optimize is maintained by KOTAN.ai. For technical support, private pilot inquiries, integration requirements or commercial licensing, contact **contact@kotan.ai** or visit [kotan.ai](https://www.kotan.ai).

For non-sensitive bugs and feature requests, use [GitHub Issues](https://github.com/KOTAN-AI/floor-price-optimizer/issues). Include the release or commit, operating system and steps to reproduce. Do not include auction logs, commercially sensitive data, credentials or other confidential information in public issues.

To contribute, see [CONTRIBUTING.md](CONTRIBUTING.md). Report suspected vulnerabilities privately following [SECURITY.md](SECURITY.md).

## License and trademarks

Copyright © 2026 KOTAN AI.

KOTAN Optimize is free software: you can redistribute it and/or modify it under the terms of the
[GNU Affero General Public License v3.0](LICENSE). It is distributed WITHOUT ANY WARRANTY. If you run a
modified version as a network service, the AGPL requires you to offer its source code to that
service's users.

Need different terms, for example to embed KOTAN Optimize in a proprietary product? Commercial licences are
available: contact@kotan.ai.

"KOTAN", "KOTAN.ai" and the KOTAN.ai logo are trademarks of KOTAN AI and are not covered by the code
license. See [TRADEMARKS.md](TRADEMARKS.md).

Contributions are accepted under the [Contributor License Agreement](CLA.md), and everyone taking part
follows the [Code of Conduct](CODE_OF_CONDUCT.md). Report security issues privately as described in
[SECURITY.md](SECURITY.md).
