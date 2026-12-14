"""Training pipeline: readiness checks -> split -> fit -> evaluate -> select.

Two model families are always compared on the same validation period:
* statistical baseline: logistic regression (fill) and per-placement median (price)
* gradient-boosted trees (scikit-learn HistGradientBoosting), monotone in the floor

The family with the better validation score is selected for simulation. If the
data cannot support training, no model is produced and the reason is returned.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ..domain.dataset import Dataset
from ..domain.metrics import clean_float
from ..domain.schema import Granularity, PriceBasis
from . import evaluation as ev
from .features import FLOOR_FEATURE, FeatureSpec, fit_spec, transform
from .split import chronological_split

MIN_ROWS = 1_000
MIN_CLASS_COUNT = 50
MIN_ROWS_FOR_GBDT = 5_000
MIN_DISTINCT_FLOORS = 5
MAX_TRAIN_ROWS = 400_000


@dataclass
class TrainingParams:
    valid_fraction: float = 0.2
    max_iter: int = 200
    learning_rate: float = 0.08
    max_leaf_nodes: int = 31
    min_samples_leaf: int = 100
    seed: int = 0


@dataclass
class TrainingOutcome:
    status: str  # "trained" | "baseline_only" | "insufficient_data" | "failed"
    message: str
    record: dict[str, Any] = field(default_factory=dict)
    artifact: dict[str, Any] | None = None


@dataclass
class ModelBundle:
    """Everything needed to predict at an arbitrary floor."""

    spec: FeatureSpec
    fill_model: Any
    fill_family: str  # "gbdt" | "logistic"
    price_model: Any | None
    price_family: str | None  # "gbdt" | "placement_median"
    price_smearing: float
    placement_median: dict[str, float]
    global_median_price: float | None
    floor_range: tuple[float, float]

    def predict_fill(self, table: pd.DataFrame, floor: float | None = None) -> np.ndarray:
        X = transform(table, self.spec, floor)
        return self.fill_model.predict_proba(X)[:, 1]

    def predict_price(self, table: pd.DataFrame, floor: float | None = None) -> np.ndarray | None:
        if self.price_family == "gbdt":
            X = transform(table, self.spec, floor)
            pred = np.exp(self.price_model.predict(X)) * self.price_smearing
            if floor is not None:
                pred = np.maximum(pred, floor)  # a filled impression never clears below its floor
            return pred
        if self.price_family == "placement_median":
            if "placement_id" in table.columns:
                base = table["placement_id"].astype(str).map(self.placement_median).fillna(self.global_median_price)
            else:
                base = pd.Series(self.global_median_price, index=table.index)
            pred = base.to_numpy(dtype=float)
            return np.maximum(pred, floor) if floor is not None else pred
        return None


def _logistic(spec: FeatureSpec, seed: int) -> Pipeline:
    pre = ColumnTransformer([
        ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=20), spec.categorical),
        ("num", StandardScaler(), spec.numeric),
    ])
    return Pipeline([("pre", pre), ("clf", LogisticRegression(max_iter=500, C=1.0, random_state=seed))])


def _monotone(spec: FeatureSpec, direction: int) -> list[int]:
    return [direction if c == FLOOR_FEATURE else 0 for c in spec.columns]


def readiness(ds: Dataset) -> tuple[bool, list[str]]:
    reasons = []
    m = ds.meta
    if m.stored_granularity == Granularity.AGGREGATE:
        reasons.append("Aggregated data has no per-auction outcomes to learn from; auction-level rows are needed.")
    if not m.has("auction_filled"):
        reasons.append("No fill outcome (auction_filled): the fill-probability model has no target.")
    if not m.has("existing_floor_price"):
        reasons.append("No existing floor price: models cannot learn how outcomes depend on the floor.")
    if reasons:
        return False, reasons
    t = ds.table
    if len(t) < MIN_ROWS:
        reasons.append(f"Only {len(t):,} auctions; at least {MIN_ROWS:,} are required.")
    filled = int(t["auction_filled"].sum())
    if min(filled, len(t) - filled) < MIN_CLASS_COUNT:
        reasons.append(f"Too few filled ({filled:,}) or unfilled ({len(t) - filled:,}) auctions; at least "
                       f"{MIN_CLASS_COUNT} of each are needed.")
    return not reasons, reasons


def train(ds: Dataset, params: TrainingParams) -> TrainingOutcome:
    started = time.perf_counter()
    ok, reasons = readiness(ds)
    if not ok:
        return TrainingOutcome("insufficient_data", " ".join(reasons), {"reasons": reasons})

    t = ds.table.reset_index(drop=True)
    t = t[t["existing_floor_price"].notna()].reset_index(drop=True)
    if len(t) > MAX_TRAIN_ROWS:
        t = t.sample(MAX_TRAIN_ROWS, random_state=params.seed).sort_index().reset_index(drop=True)
    split = chronological_split(t, params.valid_fraction, params.seed)
    tr, va = t.loc[split.train_idx], t.loc[split.valid_idx]
    y_tr = tr["auction_filled"].to_numpy(dtype=int)
    y_va = va["auction_filled"].to_numpy(dtype=int)
    if min(y_va.sum(), len(y_va) - y_va.sum()) < MIN_CLASS_COUNT // 2:
        msg = "The validation period has too few filled or unfilled auctions to evaluate a model."
        return TrainingOutcome("insufficient_data", msg, {"reasons": [msg]})

    spec = fit_spec(tr)
    X_tr, X_va = transform(tr, spec), transform(va, spec)
    distinct_floors = int(t["existing_floor_price"].round(2).nunique())
    floor_learnable = distinct_floors >= MIN_DISTINCT_FLOORS
    warnings: list[str] = []
    if split.warning:
        warnings.append(split.warning)
    if not floor_learnable:
        warnings.append(f"Only {distinct_floors} distinct floor values: the model cannot learn how outcomes "
                        "respond to floor changes and will not be offered for floor simulation.")

    use_gbdt = len(tr) >= MIN_ROWS_FOR_GBDT
    if not use_gbdt:
        warnings.append(f"{len(tr):,} training rows (< {MIN_ROWS_FOR_GBDT:,}): only the statistical baseline was fitted.")

    # ---- fill models
    families: dict[str, dict[str, Any]] = {}
    base_rate = float(y_tr.mean())
    logit = _logistic(spec, params.seed).fit(X_tr, y_tr)
    p_log = logit.predict_proba(X_va)[:, 1]
    families["logistic"] = {"model": logit, "p": p_log,
                            "metrics": ev.classification_metrics(y_va, p_log, base_rate)}
    if use_gbdt:
        gb = HistGradientBoostingClassifier(
            max_iter=params.max_iter, learning_rate=params.learning_rate, max_leaf_nodes=params.max_leaf_nodes,
            min_samples_leaf=params.min_samples_leaf, categorical_features=[spec.columns.index(c) for c in spec.categorical],
            monotonic_cst=_monotone(spec, -1), random_state=params.seed, early_stopping=False,
        ).fit(X_tr, y_tr)
        p_gb = gb.predict_proba(X_va)[:, 1]
        families["gbdt"] = {"model": gb, "p": p_gb, "metrics": ev.classification_metrics(y_va, p_gb, base_rate)}
    fill_family = min(families, key=lambda k: families[k]["metrics"]["log_loss"])
    p_sel = families[fill_family]["p"]

    # ---- price models (conditional on fill)
    price_col = {PriceBasis.CLEARING_PRICE: "clearing_price", PriceBasis.WINNING_BID: "winning_bid_price"}.get(
        ds.meta.price_basis)
    price_info: dict[str, Any] | None = None
    price_model, price_family, smear = None, None, 1.0
    placement_median: dict[str, float] = {}
    global_median = None
    if price_col:
        ftr = tr[tr["auction_filled"] & tr[price_col].gt(0)]
        fva = va[va["auction_filled"] & va[price_col].gt(0)]
        if len(ftr) >= MIN_CLASS_COUNT and len(fva) >= MIN_CLASS_COUNT // 2:
            global_median = float(ftr[price_col].median())
            if "placement_id" in ftr.columns:
                placement_median = ftr.groupby(ftr["placement_id"].astype(str))[price_col].median().to_dict()
                ref_va = fva["placement_id"].astype(str).map(placement_median).fillna(global_median).to_numpy()
            else:
                ref_va = np.full(len(fva), global_median)
            ref_va = np.maximum(ref_va, fva["existing_floor_price"].to_numpy())
            y_price = fva[price_col].to_numpy(dtype=float)
            price_metrics = {"placement_median": ev.regression_metrics(y_price, ref_va, ref_va)}
            price_family = "placement_median"
            if use_gbdt and len(ftr) >= MIN_ROWS_FOR_GBDT // 2:
                Xp_tr, Xp_va = transform(ftr, spec), transform(fva, spec)
                gbr = HistGradientBoostingRegressor(
                    max_iter=params.max_iter, learning_rate=params.learning_rate,
                    max_leaf_nodes=params.max_leaf_nodes, min_samples_leaf=params.min_samples_leaf,
                    categorical_features=[spec.columns.index(c) for c in spec.categorical],
                    monotonic_cst=_monotone(spec, 1), random_state=params.seed, early_stopping=False,
                ).fit(Xp_tr, np.log(ftr[price_col].to_numpy(dtype=float)))
                resid = np.log(ftr[price_col].to_numpy(dtype=float)) - gbr.predict(Xp_tr)
                smear = float(np.mean(np.exp(resid)))  # Duan smearing: unbiased mean on the CPM scale
                pred = np.maximum(np.exp(gbr.predict(Xp_va)) * smear, fva["existing_floor_price"].to_numpy())
                price_metrics["gbdt"] = ev.regression_metrics(y_price, pred, ref_va)
                if price_metrics["gbdt"]["mae"] <= price_metrics["placement_median"]["mae"]:
                    price_model, price_family = gbr, "gbdt"
            price_info = {"target": price_col, "unit": f"CPM ({ds.meta.currency})", "families": price_metrics,
                          "selected": price_family}

    floors = t["existing_floor_price"]
    bundle = ModelBundle(spec, families[fill_family]["model"], fill_family, price_model, price_family, smear,
                         placement_median, global_median,
                         (float(floors.quantile(0.02)), float(floors.quantile(0.98))))

    # ---- revenue-oriented check: predicted vs observed RPM at the floors actually used
    seg_by = "placement_id" if "placement_id" in va.columns else (spec.categorical[0] if spec.categorical else None)
    revenue_check = None
    segment_eval: list[dict] = []
    pp = bundle.predict_price(va) if price_family else None
    frame = pd.DataFrame({"filled": y_va, "p_fill": p_sel,
                          "revenue": va["revenue"].to_numpy(dtype=float) if ds.meta.revenue_available else np.nan,
                          "pred_revenue": (p_sel * pp / 1000.0) if pp is not None else np.nan})
    if seg_by:
        frame[seg_by] = va[seg_by].astype(str).to_numpy()
        segment_eval = ev.segment_table(frame, seg_by)
    if pp is not None and ds.meta.revenue_available:
        obs, pred = float(frame["revenue"].mean() * 1000), float(frame["pred_revenue"].mean() * 1000)
        revenue_check = {"observed_rpm": clean_float(obs), "predicted_rpm": clean_float(pred),
                         "relative_error": clean_float((pred - obs) / obs) if obs else None,
                         "note": "Predicted vs observed RPM on the validation period at the floors that were "
                                 "actually in force. This checks calibration, not counterfactual accuracy."}

    # ---- bid participation (reported only)
    bid_info = None
    if ds.meta.has("bid_count") and use_gbdt:
        btr, bva = tr["bid_count"].astype(float), va["bid_count"].astype(float)
        if btr.notna().all() and bva.notna().all():
            Xb_spec = FeatureSpec(spec.categorical, [c for c in spec.numeric if c != FLOOR_FEATURE], spec.categories)
            bgb = HistGradientBoostingRegressor(
                loss="poisson", max_iter=params.max_iter, learning_rate=params.learning_rate,
                categorical_features=list(range(len(Xb_spec.categorical))), random_state=params.seed,
                early_stopping=False,
            ).fit(transform(tr, Xb_spec)[Xb_spec.columns], btr)
            pb = bgb.predict(transform(va, Xb_spec)[Xb_spec.columns])
            bid_info = {"target": "bid_count", "metrics": ev.regression_metrics(
                bva.to_numpy(), pb, np.full(len(bva), btr.mean())),
                "note": "Reported for diagnostics; not used by the simulator."}

    fill_metrics = {k: v["metrics"] for k, v in families.items()}
    record = {
        "status": "trained" if use_gbdt else "baseline_only",
        "usable_for_simulation": floor_learnable,
        "validation": {"strategy": split.strategy, "cutoff": split.cutoff, "train_period": split.train_period,
                       "valid_period": split.valid_period, "train_rows": int(len(tr)), "valid_rows": int(len(va)),
                       "valid_fraction": params.valid_fraction},
        "features": spec.to_dict(),
        "fill_model": {"target": "auction_filled", "families": fill_metrics, "selected": fill_family,
                       "calibration": ev.calibration_table(y_va, p_sel),
                       "ece": ev.expected_calibration_error(y_va, p_sel)},
        "price_model": price_info,
        "bid_model": bid_info,
        "revenue_check": revenue_check,
        "segment_evaluation": segment_eval[:40],
        "segment_by": seg_by,
        "floor_range": [clean_float(x) for x in bundle.floor_range],
        "distinct_floors": distinct_floors,
        "warnings": warnings,
        "limitations": [
            "Floor effects are learned from historical floor variation, which may be confounded with other "
            "factors (e.g. floors set higher on more valuable traffic). A randomized floor test is the "
            "reliable source of floor variation.",
            "Bidders' strategic responses to a new floor policy are not modelled.",
            "Predictions outside the observed floor range are extrapolations and are flagged in the simulator.",
        ],
        "training_seconds": round(time.perf_counter() - started, 2),
        "params": params.__dict__,
    }
    msg = ("Model trained." if use_gbdt else "Statistical baseline trained (not enough data for GBDT).")
    return TrainingOutcome(record["status"], msg, record, {"bundle": bundle})
