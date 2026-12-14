# API

Base URL `http://localhost:8000`. The interactive documentation lives at `/docs`, and the OpenAPI spec at
`/openapi.json`. Every request and response body is a Pydantic model (`backend/app/api/schemas.py`).

**Authentication:** send `X-API-Key: <key>`. Keys map to tenants via `YI_API_KEYS`. In demo mode
(default), requests without a key act as the `demo` tenant. A wrong key → 401. A record belonging to
another tenant → 404.

**Units:** prices are CPM in the dataset currency, and revenue is in the dataset currency.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Status, version, auth mode |
| GET | `/api/v1/datasets` | List datasets (this tenant) |
| POST | `/api/v1/datasets/synthetic` | Generate the demo dataset (configurable). The path keeps the technical name "synthetic". |
| POST | `/api/v1/datasets/upload` | Multipart CSV upload → column profile, preview, suggested mapping |
| POST | `/api/v1/datasets/validate` | Validate a mapping and unit declarations without importing |
| POST | `/api/v1/datasets/import` | Validate and import (422 with the report on failure) |
| GET | `/api/v1/datasets/{id}` | Dataset metadata |
| DELETE | `/api/v1/datasets/{id}` | Delete dataset and its models, experiments and policies |
| GET | `/api/v1/datasets/{id}/summary` | Metadata, capabilities, provenance, preview, missing counts |
| GET | `/api/v1/datasets/{id}/overview` | Dashboard KPIs, time series, floor distribution, breakdowns |
| GET | `/api/v1/inventory/dimensions?dataset_id=` | Dimension values and date range |
| GET | `/api/v1/inventory/segments?dataset_id=&group_by=&country=US…` | Segment KPIs and flags |
| POST | `/api/v1/inventory/segment-detail` | Drill-down for one segment |
| GET | `/api/v1/simulation/objectives` | Objective presets and their exact constraints |
| POST | `/api/v1/simulation/run` | Candidate evaluation + policy-engine recommendation |
| POST | `/api/v1/recommendations` | Recommendation only (same engine) |
| POST | `/api/v1/models/train` | Train and evaluate (synchronous) |
| GET | `/api/v1/models[?dataset_id=]` | Training runs |
| GET | `/api/v1/models/{id}` | One run with all metrics |
| POST | `/api/v1/experiments/design` | Sample size and duration (no record created) |
| POST | `/api/v1/experiments` | Save an experiment configuration |
| GET | `/api/v1/experiments`, `/api/v1/experiments/{id}` | List / get |
| POST | `/api/v1/experiments/{id}/simulate` | Simulated run with guardrails |
| GET | `/api/v1/datasets/{id}/observed-experiments` | Experiments recorded in the data |
| POST | `/api/v1/policies` | Save a draft floor policy |
| GET | `/api/v1/policies` | List policies |
| POST | `/api/v1/policies/{id}/status` | `active` / `paused` / `rolled_back` (demo: affects only this app) |
| POST | `/api/v1/decisions/floor` | Floor for an auction context, with fallback |

## Examples

```bash
# Load demo data
DS=$(curl -s -X POST localhost:8000/api/v1/datasets/synthetic -H 'Content-Type: application/json' -d '{}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["dataset_id"])')

# Segments by placement for US traffic
curl -s "localhost:8000/api/v1/inventory/segments?dataset_id=$DS&group_by=placement_id&country=US"

# Recommendation
curl -s -X POST localhost:8000/api/v1/recommendations -H 'Content-Type: application/json' -d '{
  "dataset_id": "'$DS'",
  "filters": {"placement_id": ["nw-article-native"], "country": ["US"]},
  "constraints": {"objective": "balanced", "min_fill_rate": 0.5}
}'

# Upload a CSV
curl -s -X POST localhost:8000/api/v1/datasets/upload -F file=@examples/example_auction_log.csv
```

### Simulation request

```json
{
  "dataset_id": "ds_…",
  "filters": {"placement_id": ["nw-article-native"], "country": ["US"]},
  "current_floor": 1.5,
  "floor_range_min": 0, "floor_range_max": 4, "floor_range_step": 0.1,
  "method": "auto",
  "constraints": {
    "objective": "balanced",
    "min_fill_rate": 0.0,
    "max_fill_decline_pp": null,
    "max_floor_change_pct": null,
    "floor_min": 0, "floor_max": null,
    "min_observations": 1000
  }
}
```

Notes on the request:
* `null` constraints use the objective preset.
* `current_floor` defaults to the segment's median observed floor.
* `method` is `auto`, `replay` or `model`.

The response contains:
* `method` (with assumptions)
* `candidates`: every candidate with fill, CPM, RPM, ΔRPM with 95% CI, support, violations and
  eligibility
* `recommendation` (see below)
* `observed` metrics
* `reconciliation`
* `data_source` and `result_kind` (`simulation` or `model_prediction`)

### Recommendation

```json
{
  "segment": {...}, "segment_label": "Geography: US · Placement: nw-article-native",
  "current_floor": 1.5, "recommended_floor": 0.9, "action": "change_floor",
  "objective": "balanced", "constraints": {... effective values ...},
  "baseline": {"floor": 1.5, "fill_rate": 0.554, "avg_cpm": 1.86, "rpm": 1.031, "n_obs": 3839},
  "expected": {"floor": 0.9, "rpm": 1.155, "delta_rpm_pct": 12.0, "delta_rpm_ci_low_pct": 10.1, ...},
  "evidence": {"method": "replay", "candidates_evaluated": 44, "candidates_eligible": 7, ...},
  "reason": "Floor 0.90 (from 1.50) has the highest estimated revenue per 1,000 opportunities ...",
  "fallback": "If the recommendation cannot be served or a guardrail is breached, the floor reverts to the baseline 1.50.",
  "limitations": ["Demo data: results are an illustrative scenario, ..."]
}
```

The figures above come from the demo dataset and are illustrative.

`action` is `retain_baseline` in each of these cases:
* the segment has fewer than `min_observations` observations
* no candidate satisfies every constraint
* no candidate meets the objective's evidence rule

### Floor decision

```bash
curl -s -X POST localhost:8000/api/v1/decisions/floor -H 'Content-Type: application/json' \
  -d '{"context": {"placement_id": "nw-article-native", "country": "US"}, "default_floor": 1.5}'
# {"floor": 0.9, "source": "policy", "policy_id": "pol_…", "server_latency_ms": 0.03, ...}
```

`source` is `policy`, `fallback_default` (no active policy matches) or `fallback_timeout` (lookup
exceeded `YI_DECISION_TIMEOUT_MS`).

Latency shown in the UI is measured locally. No production latency or throughput is claimed.

## Status codes

| Code | Meaning |
|---|---|
| 200 / 201 / 204 | Success |
| 400 | File cannot be read (type, size, encoding, malformed CSV) |
| 401 | Invalid or missing API key (when demo mode is off) |
| 404 | Not found or not owned by this tenant |
| 422 | Request validation errors, failed import validation, an unsupported analysis for this data, or empty segments |
| 500 | Unexpected error (details in server log; request bodies are not logged) |
