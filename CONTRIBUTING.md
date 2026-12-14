# Contributing to KOTAN.ai

Thanks for your interest. Bug reports, documentation fixes and pull requests are all welcome.

KOTAN.ai is maintained by KOTAN AI. We read every issue and pull request, but we can't promise a
response time or that every change will be merged. For anything larger than a small fix, please open
an issue first so we can agree on the approach before you invest time.

## Before your first pull request

- **Contributor License Agreement.** Contributions are accepted under the [KOTAN.ai CLA](CLA.md). A
  bot will ask you to accept it on your first pull request, by posting the comment
  `I have read the CLA Document and I hereby sign the CLA`. You only do this once. It lets KOTAN AI also offer
  the project under other license terms. Your contribution always stays available under the AGPL-3.0.
- **Code of conduct.** Everyone taking part follows our [Code of Conduct](CODE_OF_CONDUCT.md).
- **Security issues** go to contact@kotan.ai, not to a public issue. See [SECURITY.md](SECURITY.md).

## Development setup

Requirements: Python 3.11+ and Node.js 20.19+. See the [README](README.md#quick-start) for running the
app.

```bash
# Backend
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pytest

# Frontend
cd frontend
npm install
npm run typecheck
npm test
npm run build
```

CI runs all of these on every pull request, plus a Docker build. Please make sure they pass locally.

## How the code is organised

Read [docs/architecture.md](docs/architecture.md) and [docs/DECISIONS.md](docs/DECISIONS.md) first.
The main rules:

- **Dependencies point inwards:** `api → services → domain / modeling`. Code in `backend/app/domain`
  and `backend/app/modeling` must not import FastAPI or storage, so it stays testable on in-memory
  DataFrames.
- **One unit convention.** Prices are CPM in the dataset currency; revenue is in currency units.
  Conversion happens once, at import.
- **Never invent data.** A metric whose inputs are missing is `None` (shown as "—"), never 0. Every
  canonical field is observed, derived by a named rule, or absent.
- **Say where numbers come from.** Results carry a data-source label (demo data, uploaded, simulated,
  model prediction…) and state their assumptions.
- **Tenant isolation.** All data access goes through `Storage.for_tenant(...)`. Never take a tenant id
  from the client.

## Pull requests

- Keep each pull request focused on one change.
- Add or update tests for behaviour changes. Domain logic should be tested without the HTTP layer.
- Update the docs and [CHANGELOG.md](CHANGELOG.md) when behaviour, the API or the data schema changes.
- Don't commit customer data, real auction logs or credentials. Example data must be generated.

## Reporting bugs

Open an issue with what you did, what you expected, what happened, and your OS, Python and Node
versions. For data problems, a few anonymised or generated rows that reproduce the issue help most.
