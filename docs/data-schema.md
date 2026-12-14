# Data schema

## Three kinds of source data

| Granularity | One row is… | Supports |
|---|---|---|
| **Bid-level** | one bid. Rows sharing an `event_id` belong to the same auction. | Everything: full bid landscape and exact offline replay of any floor. Rolled up to auctions at import, and the bids are kept. |
| **Auction-level** | one auction opportunity, with its outcome and ideally its top bids. | Metrics, models. Replay when the highest and second-highest bids are present (second-price), or the highest bid (first-price). |
| **Aggregated** | one period × segment with `opportunities`, `impressions`, `revenue`. | Descriptive metrics only. No per-auction replay or model training. |

## Canonical fields

Defined in `backend/app/domain/schema.py`. None are mandatory in general. Requirements depend on the
granularity and the analysis.

| Field | Type | Notes |
|---|---|---|
| `event_id` | string | Required for bid-level. Generated from the row number for auction-level if absent (recorded as derived). |
| `event_timestamp` | timestamp | ISO 8601 (with or without offset), epoch s/ms, or `yyyyMMddHHmmssSSS`. Naive values are interpreted in the declared timezone. Everything is stored in UTC. |
| `publisher_id`, `placement_id`, `inventory_type`, `device_type`, `country` | string | Segmentation dimensions. |
| `existing_floor_price` | price | Floor in force for the auction. |
| `bid_count` | int | Bids received. |
| `highest_bid_price`, `second_highest_bid_price` | price | Including bids below the floor, if logged. |
| `winning_bid_price` | price | Winner's bid. Equals the price paid only in first-price auctions. |
| `clearing_price` | price | Price the winner paid. |
| `auction_filled` | bool | `true/false`, `yes/no`, `1/0`. |
| `revenue` | money | Amount earned for the event. |
| `currency` | string | One currency per dataset (no FX conversion). |
| `experiment_id`, `floor_policy_id` | string | Experiment and arm labels. |
| `bid_price`, `bidder_id` | price / string | Bid-level only. |
| `opportunities`, `impressions` | int | Aggregated only. |

### Units

Declared at import, converted once. **Prices** are stored as CPM in major currency units. Accepted
inputs: `cpm`, `per_impression` (×1000), `cpm_micros` (÷10⁶), `cpm_minor` (÷100, e.g. cents or fen).
**Revenue** is stored in major currency units. Accepted inputs: `currency`, `minor`, `micros`.

The validator checks unit consistency without changing data:
* It warns if the median price is implausible for the declared unit, and suggests a unit.
* It fails import if revenue per impression is more than 50× away from clearing price ÷ 1000, which
  means revenue and prices are on different scales.

## Field provenance

Every canonical field is recorded as:

* **observed**: mapped from a named source column
* **derived**: computed by a stated rule. Examples:
  * `bid_count` and top bids rolled up from bid rows
  * `auction_filled` from "highest bid ≥ floor" under declared auction rules
  * `clearing_price` = max(second bid, floor) for second-price
  * revenue derived from clearing price, **only when the user explicitly opts in**
* **absent**: not available. Nothing is filled in.

## Validation rules

Errors block import unless "drop invalid rows" is enabled. In that case they become warnings, and the
rows are removed and counted. Every issue reports a count and up to five example rows.

| Check | Severity |
|---|---|
| Wrong file type, empty file, >limit, binary content, malformed CSV, duplicate column names | rejected at upload |
| Header but no rows | error |
| Mapping to unknown columns or fields, a column mapped twice, field not applicable to granularity | error |
| No outcome field (auction-level), no `event_id`/`bid_price` (bid-level), no `opportunities` (aggregated) | error |
| Non-numeric values in numeric fields, negative prices/revenue/counts, non-integer counts, invalid booleans, unparseable timestamps | error (or dropped) |
| Multiple currencies | error |
| Second-highest bid above highest bid; impressions above opportunities | error |
| Revenue/price scale mismatch | error |
| Missing timestamps, implausible price unit, cleared below floor, cleared above winning bid, duplicate event ids, derived fill outcome, filled without price | warning |

## Capabilities

`backend/app/domain/capabilities.py` decides, per dataset, whether each analysis is **supported**,
**partial** (with the limitation stated) or **unsupported** (with the fields that would unlock it). The
capabilities are:

* volume, fill rate, winning CPM, revenue/RPM
* bid participation, bid landscape
* comparison against existing floors
* offline floor replay, model training
* time series, segmentation
* observed experiments

Examples of what this means in practice:

* Winning prices without losing bids → bid landscape *unsupported*. Second-price replay *unsupported*.
* First-price with winning bids only → replay *partial*. Raising floors can be replayed; lowering them
  cannot.
* Unfilled auctions without logged bids → `below_floor_bids_censored`. Candidates below the current
  floor are marked not evaluable.
* No existing floor → no comparison against known floor settings, and no model training.
* Auction type not declared → replay unsupported, because the clearing price under a new floor depends
  on it.

## Synthetic generator

See `backend/app/domain/synthetic.py`. The generative story, per auction:
1. Pick a placement, device, country and time.
2. Draw a latent impression value from: placement base CPM × device × geo × hour × weekday × demand
   regime × per-auction noise.
3. Draw the number of bidders from a Poisson distribution.
4. Each bid = value × that bidder's own log-normal noise.
5. Set the floor from the publisher's rules: placement floor × geo tier, plus a manual change on day 10
   and a randomised 12% floor test (control / −25% / +25%) labelled with `experiment_id`.
6. Derive the outcome from the bids under the declared auction type.

Bidders do not react to floors. Several floors are deliberately miscalibrated, for example geo tiers
set too high for low-value geographies. Segment sizes vary, so some segments fall below the
1,000-observation threshold.
