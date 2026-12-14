# Architecture

## Overview

```
frontend/  React 19 + TypeScript + Vite + Tailwind + Recharts
   │  fetch /api/v1/*  (dev proxy → :8000)
backend/   FastAPI
   app/api/        routes.py (thin HTTP layer), schemas.py (Pydantic request/response models)
   app/services/   orchestration per feature: datasets, analytics, simulation, models, experiments, policies
   app/domain/     pure domain logic, no HTTP and no storage:
                   schema, units, metrics, capabilities, ingestion,
                   synthetic, replay, policy
   app/modeling/   features, split, training, evaluation
   app/storage/    store.py: SQLite metadata + Parquet tables + joblib artifacts, tenant-scoped
```

Dependencies point inwards: `api → services → domain/modeling → (nothing)`. The domain layer never
imports FastAPI or storage, so it can be tested on in-memory DataFrames. Most tests do exactly that.

## Data flow

1. **Ingest.** `parse_file` reads text safely: type, size, binary and encoding checks, and delimiter sniffing.
   `profile_columns` and `suggest_mapping` drive the mapping UI. `build_dataset` validates, converts units to
   CPM, records field provenance and produces a canonical table. Bid-level uploads are rolled up to
   auctions, and the bids are kept.
   The synthetic generator produces the same canonical tables directly. It is a separate module and never
   touches uploaded data.
2. **Store.** One Parquet table per dataset (plus `bids.parquet` if present), with metadata in SQLite. A
   small in-process LRU cache keeps recent datasets in memory.
3. **Describe.** `Dataset.measure_frame()` turns any dataset (auction or aggregate) into additive measures
   (opportunities, filled, revenue, price sums, bid sums). Every KPI in the product is computed from these
   sums by `domain/metrics.py`, so all screens use the same definitions.
4. **Estimate.** For a segment, `services/simulation.py` picks a method:
   * **Bid replay** (`domain/replay.py`) when per-auction bids and the auction type are known. It
     reconciles against recorded history, and confidence intervals are clustered by day.
   * **Model-based** when a trained model exists. Only within the segment's observed floor range.
   * Otherwise **unsupported**, with the fields that would unlock it.
5. **Decide.** `domain/policy.py` applies the objective and constraints to the candidate estimates and
   returns a structured `Recommendation`. It does not know where the estimates came from.
6. **Validate.** `services/experiments.py` handles design (power), hash randomisation, simulated arms,
   guardrails and rollback, plus analysis of experiments recorded in the data.
7. **Serve.** `services/policies.py` keeps an in-memory table of active policies per tenant. The decision
   endpoint matches context to the most specific policy and falls back to the caller's default floor on
   no match or on timeout.

## Multi-tenancy

* Every record (dataset, upload, model, experiment, policy) carries a `tenant_id`. Files live under
  `tenants/<tenant>/…`.
* All data access goes through `Storage.for_tenant(tenant_id)` → `TenantStore`. Every SQL query filters
  on `tenant_id`, and another tenant's record raises `NotFound`. That surfaces as 404, so ids cannot be
  used to probe other tenants.
* The tenant comes from the `X-API-Key` header via a configured key→tenant map. A client-supplied tenant
  id is never trusted. `X-Tenant-ID` is ignored, and a test asserts this.
* **Demo mode** (on by default) maps requests without a key to the `demo` tenant. This is a local
  convenience and **not** authentication.
* Datasets are never mixed. Simulations, models and experiments always run on exactly one dataset. A
  model can only be used with the dataset it was trained on. No cross-customer model is trained.
* Ids are validated against `^[A-Za-z0-9_-]{1,64}$` before touching the filesystem, which prevents path
  traversal.

## Error handling

* Ingestion errors (unreadable file) → 400. Validation findings come back as a report: errors block import
  (422 on `/import`), warnings do not.
* Domain `ValueError`s (bad segment, invalid range, unsupported analysis) → 422 with a readable `detail`.
  Missing or foreign records → 404.
* Unhandled exceptions → 500 with a generic message. The log records method and path only, never request
  bodies or uploaded rows.
* Model training failures are caught, persisted as a `failed` run and shown in the Model Lab.
* The frontend has a 60 s request timeout, distinguishes "API unreachable" from API errors, and shows
  loading, empty and error states on every page.

## Path to production

What would need to change before a real pilot or shared deployment:

| Area | Demo | Production |
|---|---|---|
| Authentication | Demo mode / static API keys | OIDC/OAuth2 for users, managed API keys or mTLS for services |
| Authorisation | Tenant from API key | Per-tenant roles (viewer, analyst, approver for policy activation), audit log |
| Metadata | SQLite | PostgreSQL with row-level security on `tenant_id` |
| Data | Local Parquet | Object storage, per-tenant prefixes, encryption at rest, retention policies; DuckDB/Spark for scale |
| Secrets | Env vars | Secrets manager; no secrets in config files |
| Training | Synchronous request | Job queue with status polling; resource limits |
| Decision serving | In-process table | Policy tables pushed to the SSP / Prebid Server module edge; decisions never block the auction |
| Experiments | Simulated on history | Hash assignment in the auction path, exposure logging, sequential monitoring with alpha spending |
| Integrations | None | Batch log export connectors (S3/GCS), floor-policy publication API |
