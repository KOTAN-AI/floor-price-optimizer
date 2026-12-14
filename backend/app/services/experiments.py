"""Experiment planning, simulated evaluation, guardrails and observed-experiment analysis.

Three kinds of output are kept strictly apart:
* configuration  -- what the user planned
* simulated      -- replay of historical bids split into randomized arms
* observed       -- arms recorded in the dataset itself (experiment_id / floor_policy_id)
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from ..domain.capabilities import ReplayMode, replay_mode
from ..domain.dataset import Dataset
from ..domain.metrics import clean_float, to_jsonable
from ..domain.replay import build_inputs, replay
from .analytics import apply_filters, data_source
from .simulation import segment_label

BUCKETS = 10_000
SRM_ALPHA = 0.001


@dataclass
class RollbackConditions:
    min_fill_rate: float = 0.0  # treatment cumulative fill below this -> rollback
    max_revenue_decline_pct: float = 5.0  # treatment RPM below control by more than this -> rollback
    min_samples_before_check: int = 2_000  # treatment auctions before guardrails are evaluated


@dataclass
class ExperimentConfig:
    name: str
    dataset_id: str
    filters: dict[str, list[str]]
    baseline_floor: float
    treatment_floor: float
    treatment_allocation: float = 0.05
    start_date: str | None = None
    end_date: str | None = None
    primary_metric: str = "rpm"
    minimum_detectable_effect_pct: float = 3.0
    rollback: RollbackConditions = field(default_factory=RollbackConditions)
    salt: str = ""

    def validate(self) -> None:
        if not self.name.strip():
            raise ValueError("Experiment name is required.")
        if not 0.0 < self.treatment_allocation <= 0.5:
            raise ValueError("Treatment allocation must be greater than 0% and at most 50%.")
        if self.baseline_floor < 0 or self.treatment_floor < 0:
            raise ValueError("Floors cannot be negative.")
        if abs(self.baseline_floor - self.treatment_floor) < 1e-9:
            raise ValueError("Treatment floor must differ from the baseline floor.")
        if self.primary_metric not in ("rpm", "fill_rate", "avg_winning_cpm"):
            raise ValueError("Primary metric must be rpm, fill_rate or avg_winning_cpm.")
        if not 0 <= self.rollback.min_fill_rate <= 1:
            raise ValueError("Minimum fill rate must be between 0 and 1.")
        if not 0 <= self.rollback.max_revenue_decline_pct <= 100:
            raise ValueError("Maximum revenue decline must be between 0% and 100%.")
        if not 0.1 <= self.minimum_detectable_effect_pct <= 100:
            raise ValueError("Minimum detectable effect must be between 0.1% and 100%.")
        if self.start_date and self.end_date and pd.Timestamp(self.end_date) < pd.Timestamp(self.start_date):
            raise ValueError("End date must be on or after the start date.")


def assign_arms(event_ids: pd.Series, salt: str, allocation: float) -> np.ndarray:
    """Deterministic hash-based assignment: True = treatment.

    Depends only on the auction id and the experiment salt -- never on inventory
    attributes or outcomes -- so arms cannot be selected on anything that
    predicts revenue.
    """
    h = pd.util.hash_pandas_object(event_ids.astype(str) + "|" + salt, index=False).to_numpy()
    return (h % BUCKETS) < int(round(allocation * BUCKETS))


def required_sample(sigma: float, mu: float, mde_pct: float, allocation: float,
                    alpha: float = 0.05, power: float = 0.8) -> int | None:
    """Total auctions needed to detect a relative change ``mde_pct`` in mean revenue per auction."""
    if mu <= 0 or sigma <= 0:
        return None
    delta = mu * mde_pct / 100
    z = stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)
    return int(math.ceil(z**2 * sigma**2 * (1 / allocation + 1 / (1 - allocation)) / delta**2))


def _segment(ds: Dataset, cfg: ExperimentConfig) -> pd.DataFrame:
    seg = apply_filters(ds.table, cfg.filters, cfg.start_date, cfg.end_date)
    if seg.empty:
        raise ValueError("No auctions match this segment and date range.")
    return seg


def design(ds: Dataset, cfg: ExperimentConfig) -> dict[str, Any]:
    seg = apply_filters(ds.table, cfg.filters)
    if seg.empty:
        raise ValueError("No auctions match this segment.")
    mode, _ = replay_mode(ds)
    if mode != ReplayMode.NONE:
        rev = replay(build_inputs(seg, mode, ds.meta.auction_type), cfg.baseline_floor).revenue * 1000
        basis = "Revenue variance from replaying the segment at the baseline floor."
    elif ds.meta.revenue_available:
        rev = seg["revenue"].astype(float).to_numpy() * 1000
        basis = "Revenue variance observed in the segment (historical floors)."
    else:
        return {"available": False, "reason": "Revenue is not available, so the sample size cannot be estimated."}
    mu, sigma = float(rev.mean()), float(rev.std(ddof=1))
    n_total = required_sample(sigma, mu, cfg.minimum_detectable_effect_pct, cfg.treatment_allocation)
    days = None
    daily = None
    if "event_timestamp" in seg.columns and seg["event_timestamp"].notna().any():
        span = (seg["event_timestamp"].max() - seg["event_timestamp"].min()).total_seconds() / 86400
        daily = len(seg) / max(span, 1.0)
        days = (n_total / daily) if n_total and daily else None
    return to_jsonable({
        "available": True,
        "basis": basis,
        "baseline_rpm": clean_float(mu),
        "rpm_std_per_auction": clean_float(sigma),
        "minimum_detectable_effect_pct": cfg.minimum_detectable_effect_pct,
        "alpha": 0.05, "power": 0.8,
        "required_total_auctions": n_total,
        "required_treatment_auctions": int(math.ceil(n_total * cfg.treatment_allocation)) if n_total else None,
        "segment_daily_auctions": clean_float(daily),
        "estimated_days": clean_float(days),
        "note": "Two-sided test on mean revenue per auction with unequal allocation. Duration assumes future "
                "traffic matches the historical daily volume of this segment. Smaller allocations are safer but "
                "take longer to reach a conclusive result.",
    })


def _arm_metrics(rev: np.ndarray, filled: np.ndarray, price: np.ndarray) -> dict[str, Any]:
    n = len(rev)
    paid = price[filled]
    return {"auctions": int(n), "fill_rate": clean_float(filled.mean()) if n else None,
            "avg_winning_cpm": clean_float(paid.mean()) if len(paid) else None,
            "rpm": clean_float(rev.mean() * 1000) if n else None,
            "revenue": clean_float(rev.sum())}


def _welch(t: np.ndarray, c: np.ndarray) -> dict[str, Any]:
    if len(t) < 2 or len(c) < 2:
        return {"diff": None, "ci_low": None, "ci_high": None, "p_value": None}
    diff = t.mean() - c.mean()
    se = math.sqrt(t.var(ddof=1) / len(t) + c.var(ddof=1) / len(c))
    if se == 0:
        return {"diff": clean_float(diff), "ci_low": None, "ci_high": None, "p_value": None}
    zval = diff / se
    return {"diff": clean_float(diff), "ci_low": clean_float(diff - 1.959964 * se),
            "ci_high": clean_float(diff + 1.959964 * se), "p_value": clean_float(2 * stats.norm.sf(abs(zval)))}


def simulate(ds: Dataset, cfg: ExperimentConfig) -> dict[str, Any]:
    mode, why = replay_mode(ds)
    if mode == ReplayMode.NONE:
        raise ValueError(f"A simulated experiment needs offline replay, which this dataset does not support: {why}")
    seg = _segment(ds, cfg).sort_values("event_timestamp") if "event_timestamp" in ds.table else _segment(ds, cfg)
    treat = assign_arms(seg["event_id"], cfg.salt, cfg.treatment_allocation)
    inputs = build_inputs(seg, mode, ds.meta.auction_type)
    floors = np.where(treat, cfg.treatment_floor, cfg.baseline_floor)
    r = replay(inputs, floors)
    if r.evaluable_share < 0.99:
        raise ValueError("Some auctions cannot be replayed at these floors (unobserved bids below the existing floor).")
    rev = r.revenue

    # Sample-ratio mismatch check: is the observed split consistent with the configured allocation?
    srm_p = float(stats.binomtest(int(treat.sum()), len(treat), cfg.treatment_allocation).pvalue)

    # Daily guardrail monitor (cumulative).
    rb = cfg.rollback
    timeline: list[dict[str, Any]] = []
    rollback_day = None
    rollback_reason = None
    stop_mask = np.ones(len(seg), dtype=bool)
    if "event_timestamp" in seg.columns:
        day = pd.to_datetime(seg["event_timestamp"], utc=True).dt.floor("D").to_numpy()
        for d in np.unique(day):
            upto = day <= d
            t_m, c_m = upto & treat, upto & ~treat
            if t_m.sum() == 0 or c_m.sum() == 0:
                continue
            t_rpm, c_rpm = rev[t_m].mean() * 1000, rev[c_m].mean() * 1000
            t_fill = r.filled[t_m].mean()
            rel = (t_rpm - c_rpm) / c_rpm * 100 if c_rpm > 0 else 0.0
            checked = int(t_m.sum()) >= rb.min_samples_before_check
            breach = []
            if checked and t_fill < rb.min_fill_rate:
                breach.append(f"treatment fill {t_fill:.1%} < minimum {rb.min_fill_rate:.1%}")
            if checked and rel < -rb.max_revenue_decline_pct:
                breach.append(f"treatment RPM {rel:+.1f}% vs control breaches the −{rb.max_revenue_decline_pct:.1f}% limit")
            day_str = pd.Timestamp(d).strftime("%Y-%m-%d")
            timeline.append({"date": day_str, "treatment_auctions": int(t_m.sum()), "control_auctions": int(c_m.sum()),
                             "treatment_rpm": clean_float(t_rpm), "control_rpm": clean_float(c_rpm),
                             "relative_rpm_delta_pct": clean_float(rel), "treatment_fill": clean_float(t_fill),
                             "control_fill": clean_float(r.filled[c_m].mean()), "guardrails_checked": checked,
                             "breach": "; ".join(breach) or None})
            if breach and rollback_day is None:
                rollback_day, rollback_reason = day_str, "; ".join(breach)
                stop_mask = upto
                break

    t_idx, c_idx = treat & stop_mask, ~treat & stop_mask
    t_rev, c_rev = rev[t_idx] * 1000, rev[c_idx] * 1000
    control = _arm_metrics(rev[c_idx], r.filled[c_idx], r.price[c_idx])
    treatment = _arm_metrics(rev[t_idx], r.filled[t_idx], r.price[t_idx])
    test = _welch(t_rev, c_rev)
    c_rpm = control["rpm"] or 0
    rel = {k: clean_float(v / c_rpm * 100) if (v is not None and c_rpm) else None
           for k, v in (("diff", test["diff"]), ("ci_low", test["ci_low"]), ("ci_high", test["ci_high"]))}
    dz = design(ds, cfg)
    needed = dz.get("required_treatment_auctions") if dz.get("available") else None
    powered = needed is not None and treatment["auctions"] >= needed
    significant = test["p_value"] is not None and test["p_value"] < 0.05
    if test["p_value"] is None:
        conclusion = "No test possible: too few auctions in one of the arms."
    elif significant:
        conclusion = (f"In this simulation the RPM difference ({rel['diff']:+.1f}%) is statistically distinguishable "
                      f"from zero (Welch test, p = {test['p_value']:.2g}). It reflects replayed bids, not a live test.")
        if not powered and needed:
            conclusion += (f" The test was sized for a {cfg.minimum_detectable_effect_pct:g}% effect and stopped short "
                           f"({treatment['auctions']:,} of ~{needed:,} treatment auctions); estimates from short tests "
                           "tend to overstate the true effect.")
    elif not powered and needed:
        conclusion = (f"Inconclusive: no statistically distinguishable difference (p = {test['p_value']:.2g}), and with "
                      f"{treatment['auctions']:,} of ~{needed:,} treatment auctions the test is underpowered for a "
                      f"{cfg.minimum_detectable_effect_pct:g}% change — absence of evidence is not evidence of no effect.")
    else:
        conclusion = (f"No statistically distinguishable RPM difference (p = {test['p_value']:.2g}) with a test sized "
                      f"to detect a {cfg.minimum_detectable_effect_pct:g}% change.")

    return to_jsonable({
        "result_kind": "simulated_experiment",
        "data_source": data_source(ds),
        "label": "Simulated experiment — both arms are replays of historical bids, not live traffic.",
        "segment_label": segment_label(cfg.filters),
        "period": {"start": cfg.start_date, "end": cfg.end_date},
        "arms": {"control": {**control, "floor": cfg.baseline_floor},
                 "treatment": {**treatment, "floor": cfg.treatment_floor}},
        "rpm_difference": {**test, "relative_pct": rel["diff"], "relative_ci_low_pct": rel["ci_low"],
                           "relative_ci_high_pct": rel["ci_high"], "test": "Welch two-sample z-test on revenue per auction"},
        "powered": powered,
        "conclusion": conclusion,
        "srm": {"p_value": clean_float(srm_p), "configured_allocation": cfg.treatment_allocation,
                "observed_allocation": clean_float(treat.mean()), "mismatch": srm_p < SRM_ALPHA},
        "guardrails": {"timeline": timeline, "rollback_triggered": rollback_day is not None,
                       "rollback_date": rollback_day, "rollback_reason": rollback_reason,
                       "action": ("Simulated rollback: treatment traffic would revert to the baseline floor "
                                  f"{cfg.baseline_floor:.2f} on {rollback_day}. No external auction system was changed."
                                  if rollback_day else
                                  ("No guardrail breached during the simulated period." if any(
                                      d["guardrails_checked"] for d in timeline) else
                                   f"Guardrails were never evaluated: the treatment arm reached "
                                   f"{int(treat.sum()):,} auctions, below the {rb.min_samples_before_check:,} "
                                   "required before checks begin."))},
        "caveats": [
            "Bidders are assumed not to react to the treatment floor; a live test measures their actual response.",
            "The Welch test treats auctions as independent; day-level correlation can make intervals too narrow.",
            "Results after a rollback are not computed: the experiment stops at the breach, as it would in production.",
        ] + (["Demo data — generated for illustration only."] if ds.meta.is_synthetic else []),
    })


def observed_experiments(ds: Dataset) -> dict[str, Any]:
    if not (ds.meta.has("experiment_id") and ds.meta.has("floor_policy_id")):
        return {"available": False, "experiments": [],
                "reason": "The dataset has no experiment_id / floor_policy_id labels."}
    t = ds.table[ds.table["experiment_id"].notna()]
    out = []
    for exp_id, g in t.groupby("experiment_id"):
        arms = []
        for arm, a in g.groupby("floor_policy_id"):
            rev = a["revenue"].astype(float).to_numpy() * 1000 if ds.meta.revenue_available else None
            filled = a["auction_filled"].to_numpy(dtype=bool) if ds.meta.has("auction_filled") else None
            price_col = "clearing_price" if ds.meta.has("clearing_price") else None
            arms.append({"arm": str(arm), "auctions": int(len(a)),
                         "median_floor": clean_float(a["existing_floor_price"].median()) if ds.meta.has("existing_floor_price") else None,
                         "fill_rate": clean_float(filled.mean()) if filled is not None else None,
                         "avg_winning_cpm": clean_float(a.loc[a["auction_filled"], price_col].mean()) if price_col and filled is not None else None,
                         "rpm": clean_float(rev.mean()) if rev is not None else None, "_rev": rev})
        control = next((a for a in arms if a["arm"].lower() in ("control", "baseline")), None)
        for a in arms:
            a["is_control"] = a is control
            if control is not None and a is not control and a["_rev"] is not None and control["_rev"] is not None:
                w = _welch(a["_rev"], control["_rev"])
                base = control["rpm"] or 0
                a["rpm_vs_control_pct"] = clean_float(w["diff"] / base * 100) if base and w["diff"] is not None else None
                a["ci_low_pct"] = clean_float(w["ci_low"] / base * 100) if base and w["ci_low"] is not None else None
                a["ci_high_pct"] = clean_float(w["ci_high"] / base * 100) if base and w["ci_high"] is not None else None
                a["p_value"] = w["p_value"]
        for a in arms:
            a.pop("_rev", None)
        ts = g["event_timestamp"] if "event_timestamp" in g else None
        out.append({"experiment_id": str(exp_id), "auctions": int(len(g)), "arms": arms,
                    "period": {"start": ts.min().strftime("%Y-%m-%d"), "end": ts.max().strftime("%Y-%m-%d")}
                    if ts is not None else None,
                    "note": "Arms differ in floor multiplier, so arms pool inventory with different floors; "
                            "compare within segments for policy decisions."})
    return to_jsonable({"available": True, "result_kind": "observed_experiment", "data_source": data_source(ds),
            "label": "Observed experiment records from the dataset" + (
                " (demo data)" if ds.meta.is_synthetic else ""),
            "experiments": out})


def new_salt(name: str, filters: dict[str, list[str]], baseline_floor: float, treatment_floor: float) -> str:
    """Assignment salt derived from the experiment definition.

    Identical definitions reproduce the same randomisation (useful for audits and demos);
    changing the name gives an independent split.
    """
    key = f"{name}|{sorted((k, sorted(v)) for k, v in filters.items())}|{baseline_floor:.4f}|{treatment_floor:.4f}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]
