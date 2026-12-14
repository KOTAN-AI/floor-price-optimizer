# Modeling

Code: `backend/app/modeling/` (`features.py`, `split.py`, `training.py`, `evaluation.py`). Orchestrated
by `services/models.py`, consumed by `services/simulation.py` through the model-agnostic policy engine.

## Pipeline

1. **Readiness check.** No model is trained if any of these fail:
   * the data is auction-level, with a fill outcome and a floor
   * at least 1,000 auctions
   * at least 50 filled and 50 unfilled auctions
   * enough of each class in the validation period

   If a check fails, the run is stored as `insufficient_data` with the reasons, and no artifact is
   written.
2. **Split.** A **chronological holdout** whenever more than 95% of rows have timestamps. The most
   recent `valid_fraction` (default 20%) is held out, and training uses only earlier data. Without
   timestamps a random split is used, and it is flagged in the UI because it can overstate accuracy.
3. **Features** (deliberately few and interpretable):
   * categorical dimensions: the top 199 values per dimension, plus "other"
   * hour of day and day of week (UTC)
   * `log(1 + floor)`. The floor is the only feature the simulator varies.
4. **Fill-probability models**, both fitted and compared on the same validation period:
   * **Baseline:** logistic regression (one-hot categoricals + standardised numerics).
   * **GBDT:** scikit-learn `HistGradientBoostingClassifier` with native categorical handling and a
     **monotonic constraint**: predicted fill can never increase with the floor. Trained only with
     ≥5,000 training rows. Otherwise the run is `baseline_only`.
   * Selection: the family with the lower validation log loss.
5. **Conditional price model** (target: clearing price of filled auctions; winning bid if no clearing price):
   * **Baseline:** per-placement median price from training data, floored at the auction's floor.
   * **GBDT:** regressor on log(price), monotone non-decreasing in the floor, with Duan smearing to
     correct the retransformation bias.
   * Selection: lower validation MAE.
6. **Bid participation** (if `bid_count` exists): a Poisson GBDT. Reported for diagnostics; the
   simulator does not use it.
7. **Revenue-oriented check.** Mean predicted RPM (P(fill) × E[price | fill]) against observed RPM on
   the validation period, at the floors actually used. Also broken down by segment.

LightGBM and XGBoost were not added. scikit-learn's histogram GBDT gives the same model family with no
extra dependency.

## Metrics reported

All metrics are computed on the held-out period from the actual run:

* Fill model:
  * log loss and Brier score, against a reference that always predicts the training fill rate
  * ROC AUC
  * a 10-bin calibration table and expected calibration error
* Price model: MAE and median absolute error, against the baseline.
* Revenue check: predicted vs observed RPM and relative error.
* Segment table: n, observed/predicted fill, log loss and observed/predicted RPM per placement.

The numbers shown are never typed in or hard-coded.

### What the demo data shows (illustrative, synthetic)

On the default synthetic dataset, the selected models beat the reference on log loss and Brier, and
the GBDT price model beats the placement-median baseline on MAE. However, predicted RPM on the
validation period is about **20% below observed**. The validation window contains the generator's
"period-end demand push", which never occurs in training. This is a genuine example of temporal drift
that a chronological holdout exposes and a random split would hide. The Model Lab flags any revenue
error above 10%.

## Model statuses

| Status | Meaning |
|---|---|
| `trained` | Baseline and GBDT fitted and compared; best family selected |
| `baseline_only` | Too little data for GBDT; statistical baseline only |
| `insufficient_data` | No model. Reasons are listed. The rest of the product keeps working (replay or "unsupported") |
| `failed` | Training raised an error. It is recorded with its message, and no model version is created |

Versions (v1, v2…) are assigned per dataset, and only to successful runs.

## Using a model for simulation

Model-based simulation is only offered if the model saw at least 5 distinct floors. For a candidate
floor *f*, every historical auction in the segment (sampled to 20k rows) is scored with the floor
feature set to *f*:

    RPM(f) = mean_i [ P(fill_i | x_i, f) × E(price_i | fill, x_i, f) ]

Candidates outside the segment's observed floor range (p2–p98 ± 15%) are marked **not evaluable**,
because a monotone tree is flat beyond its data and its predictions there are meaningless. Each
candidate also reports how many observations had a floor within ±15% of it. Below the
minimum-observation constraint, it is excluded.

The model produces no confidence interval. The Conservative objective needs one, so it therefore never
recommends a change from a model-based estimate.

## Limitations

* Floor effects are learned from *historical* floor variation. That variation is confounded when
  publishers set higher floors on more valuable traffic. The synthetic data includes a randomised floor
  test, and real deployments should too.
* No model of bidder strategy: participation, bid shading and learning are not represented.
* One global model per dataset. Per-segment calibration is visible in the segment table, but not
  corrected.
