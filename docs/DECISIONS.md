# Architectural decisions

Short records of the decisions that shape the codebase. Newest last.

### D1 — FastAPI + pandas backend, React/Vite/Tailwind/Recharts frontend
A small, widely known stack: Python's data and ML ecosystem (pandas, NumPy, scikit-learn) for the
analysis, and a typed single-page app for the UI. Tested on Python 3.13 and Node 22.

### D2 — Domain logic is pure and framework-free
`app/domain` and `app/modeling` never import FastAPI or storage. Services orchestrate; routes are thin.
This keeps the maths testable on in-memory DataFrames and lets customer-specific algorithms plug in.

### D3 — One internal unit convention, applied once at import
Prices are CPM in major currency units; revenue is in major currency units per event. Users declare the
source units. Plausibility checks warn, and a revenue/price scale mismatch blocks import. Nothing is
converted twice or guessed silently.

### D4 — Field provenance instead of imputation
Every canonical field is *observed*, *derived by a named rule*, or *absent*. Revenue is never derived
from prices unless the user explicitly opts in. Unavailable metrics are `None`, never 0.

### D5 — Capabilities drive what the product offers
A single function decides whether each analysis is supported, partial or unsupported for a dataset, and
why. The UI and services consult it, rather than failing deep inside a computation.

### D6 — Offline bid replay is the primary estimator; models are secondary
Replay is exact under a clearly stated assumption (bids fixed) and can be checked against history by
reconciliation. Model-based estimates are only offered when a trained model saw enough floor variation,
and only within the observed floor range. Neither is presented as realised revenue.

### D7 — Day-clustered standard errors for replay intervals
Auctions on the same day share demand conditions. Clustering by day avoids artificially narrow
intervals. These intervals cover sampling noise only, which the UI states.

### D8 — Model-agnostic policy engine with explicit objective presets
`domain/policy.py` consumes `CandidateEstimate`s from any source. The objectives differ only in
explicit constraints and evidence rules (documented in `OBJECTIVE_PRESETS`), and all three maximise RPM.
A hard 25 pp fill-decline cap applies regardless of settings. When nothing qualifies, the engine keeps
the baseline and lists the blocking constraints. It never relaxes them. Ties are broken
deterministically.

### D9 — scikit-learn HistGradientBoosting instead of LightGBM/XGBoost
It gives the same model family, native categorical support and monotonic constraints, with no extra
dependency. A logistic regression and a per-placement median are always fitted as interpretable
baselines, and the better family on the validation period is selected.

### D10 — Chronological holdout by default
Random splits leak future demand conditions into training. With timestamps, the latest 20% is held out.
The demo data shows why: a demand surge in the validation window produces a 21% RPM prediction error,
which the UI surfaces.

### D11 — Hash-based experiment assignment and a sample-ratio check
Assignment = hash(auction id + experiment salt) mod 10,000. The salt is derived from the experiment definition (name, segment, floors), so identical definitions reproduce identical splits. It is independent of inventory attributes
and outcomes, and reproducible in an auction path. A binomial sample-ratio test flags broken
assignment. Significance is reported when p < 0.05, with a warning if the test stopped short of its
planned size. A non-significant underpowered result is reported as inconclusive.

### D12 — Tenant from API key, never from the client; demo mode is explicit
Every record has a `tenant_id`. All storage access goes through a tenant-scoped store, and foreign
records are indistinguishable from missing ones (404). Demo mode maps keyless requests to one tenant
and is labelled "not authentication" in the API and UI.

### D13 — SQLite + Parquet behind a small storage interface
This is enough for a local demo, with no services to run. The `TenantStore` interface is the seam for
PostgreSQL and object storage later.

### D14 — Synchronous training
Training on the demo data takes about 4–7 s. A job queue would add moving parts without improving the
demo. This is noted as a production change.

### D15 — Charts never use dual axes
RPM and fill rate against the floor are two stacked charts sharing the x-axis. Chart series colours
were checked with a colour-vision-deficiency palette validator. Status colours are always paired with
an icon and a label.

### D16 — Frontend route `/integration`, dev proxy scoped to `/api/v1`
An early `/api` page route collided with the dev-server proxy, so a reload sent the page request to the
backend. Found in the browser walkthrough and fixed by narrowing the proxy and renaming the route.
