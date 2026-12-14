# What the simulator can and cannot tell you

## The core problem

Historical auctions ran under one floor. They do not reveal what would have happened under another.
Changing the floor column and keeping every recorded outcome would be wrong. So would retraining on that
and calling the result a prediction. This product never does either.

## Method 1 — Offline bid replay

**When:** the dataset has every bid per auction (bid-level upload or synthetic), or at least the highest
and second-highest bids (second-price) or the highest bid (first-price). The auction type must also be
declared.

**What it does:** re-runs each historical auction in the segment with the candidate floor:

* filled ⇔ highest bid ≥ floor
* second-price: price = max(second-highest bid, floor)
* first-price: price = highest bid

**Assumptions** (shown in the UI next to every result):

1. **Bids are fixed.** Bidders would have bid the same under a different floor. In reality:
   * Bidders who see the floor in the bid request may raise or shade bids.
   * Some may stop participating.
   * In first-price auctions, a floor mainly changes bid shading, which replay cannot see at all. That
     is why first-price replay of a raised floor can only show lost fills, never gains.
2. **One uniform floor** for the whole segment. Historical floors often varied within it, for example by
   geo tier.
3. **Bid logging is complete.** If bids below the existing floor were not logged (detected as
   *censored*), lower floors are marked not evaluable instead of being guessed.

**Uncertainty:** each candidate's RPM change vs the baseline is a paired per-auction difference. Its 95%
interval uses a **day-clustered** standard error, so within-day correlation does not shrink it
artificially. This interval reflects sampling noise in the historical auctions only. It says nothing
about how bidders would respond, which is the bigger uncertainty.

**Reconciliation check:** the simulator also replays each auction at the floor it *actually* had, and
compares with the recorded fill and revenue. On the synthetic data the gap is 0.00%. On real data, a
large gap means the declared rules do not match how the auctions cleared. Common causes:
* a wrong auction type
* floors not applied to some demand (e.g. deals)
* unit errors

## Method 2 — Model-based estimate

See [modeling.md](modeling.md#using-a-model-for-simulation). It is restricted to the segment's observed
floor range and inherits the model's confounding risk. It produces no interval.

## When neither is possible

These cases are reported as **unsupported**, with the fields that would unlock the analysis:
* aggregated data
* winning prices only, under second-price
* unknown auction type and no usable model

The product does not fall back to an invented method. The suggested route is a controlled experiment.

## Synthetic data

Every simulation on the synthetic dataset is an **illustrative scenario**. The generator's bidders do
not react to floors, which is exactly the assumption replay makes. So on synthetic data, replay is
"right by construction". This makes it a good demonstration of the mechanics, and **no evidence** about
real-world uplift.

## Why the experiment step exists

Only a randomised live test measures bidder response. The Experiments page:
* sizes the test (power analysis)
* randomises by hashing auction ids, so assignment cannot correlate with inventory or outcomes
* checks the sample ratio
* monitors guardrails and simulates rollback

Its *simulated* results are still replays, with the same assumptions, and are labelled as such.

The simulated experiment reports:
* a Welch test on revenue per auction
* the sample size required for the configured minimum detectable effect

Significance is reported when p < 0.05. A significant result from a test stopped before its planned
size carries a warning that early estimates tend to overstate the effect. A non-significant result from
an underpowered test is reported as inconclusive, not as "no effect".
