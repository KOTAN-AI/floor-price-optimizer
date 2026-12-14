# Changelog

## 0.1.0 — first public release

First open-source release, under the GNU AGPL-3.0. Highlights:

- Hosted demo support: single container serving the API and the built frontend, an optional
  shared-password gate (`KOTAN_DEMO_PASSWORD`) and demo data generated at startup. Fly.io configuration
  included.
- Generated data is labelled **"Demo data"** throughout: *"Demo data — generated for illustration, not
  customer observations."* The API path `/datasets/synthetic` and the `source_kind` value `synthetic`
  are unchanged.
- Environment variables use the `YI_` prefix.
- CI on GitHub Actions: backend tests, frontend type-check, tests and build, and a container build.
- Contributor License Agreement, signed by pull-request comment (CLA Assistant Lite).

What the release contains, by area:

### Schema, synthetic data, metrics
- Canonical auction-event schema with field specs, aliases, and three granularities (bid, auction, aggregate).
- Unit conventions (CPM, per-impression, micros, minor units) with one-time conversion.
- Metric definitions: fill rate, average winning CPM, RPM, bids per auction, no-fill rate. Unavailable metrics are `None`.
- Reproducible synthetic generator: bids first, outcomes derived from them under declared second- or first-price rules. Includes demand regimes, a scheduled floor change, a labelled randomised floor test, and configurable size, floors, participation and dispersion.
- Field-capability system.

### Ingestion
- Safe CSV/TSV parsing: type, size, binary, encoding, delimiter, malformed rows, duplicate headers.
- Column profiling, alias-based mapping suggestions (unit suffixes ignored), granularity suggestion.
- Validation with counts and example rows: invalid numbers, negative prices, invalid timestamps (with timezone handling), mixed currencies, unit mismatches, bid-order errors and consistency warnings. Optional dropping of invalid rows.
- Bid-level rollup and field provenance. Revenue is derived only on explicit opt-in.

### Analytics
- Overview: KPIs, daily/weekly trends, floor distribution, breakdowns.
- Inventory segmentation by any dimension, plus floor band, weekday and hour. Filters, date range, descriptive flags and drill-down.

### Simulator and policy engine
- Offline bid replay with censoring detection, day-clustered 95% intervals, and reconciliation against recorded history.
- Model-agnostic policy engine: three objective presets, explicit constraints, a hard fill-decline cap, baseline fallback, an explanation of rejected alternatives, and deterministic tie-breaking.

### Models
- Chronological split, interpretable features, logistic and GBDT fill models (monotone in floor), median and GBDT price models, and a Poisson bid-count model.
- Validation metrics, calibration, revenue check and segment evaluation. Statuses: trained / baseline_only / insufficient_data / failed.
- Model-based simulation restricted to the observed floor range.

### Experiments
- Configuration with validation, power and duration estimates, hash assignment, simulated arms, Welch test, sample-ratio check, daily guardrails and simulated rollback.
- Analysis of experiments recorded in the data.
- Fix: a significant result is no longer reported as "inconclusive" just because the test was sized for a smaller effect. Early-stopping caveat added.
- Assignment salt derived from the experiment definition, so simulated results are reproducible.

### API
- FastAPI endpoints with Pydantic models, OpenAPI docs, and consistent 400/401/404/422/500 handling.
- Tenant-scoped storage, API-key tenant resolution and explicit demo mode.
- Floor policies (draft/active/paused/rolled back) and a decision endpoint with timeout fallback and latency measurement.

### UI, tests, docs
- Seven-section React app with data-source badges on every result, plus loading, empty and error states.
- Example upload CSVs: a clean one and one with deliberate errors.
- 75 backend tests and 11 frontend tests. Browser walkthrough of all seven demo steps.
- Fixes from the walkthrough: the `/api` page route collided with the dev proxy (renamed to `/integration`); chart dots, table wrapping, label clipping.
- Documentation: README, architecture, data schema, modeling, simulation limitations, API, demo script, decisions.
