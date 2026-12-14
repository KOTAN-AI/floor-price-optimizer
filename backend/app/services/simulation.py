"""Floor simulation: candidate evaluation + policy engine.

Two estimation methods, chosen from what the data supports:

* ``replay``  -- offline bid replay (see ``domain/replay.py``). Requires per-auction
  bids. Gives confidence intervals robust to day-level correlation.
* ``model``   -- a trained fill model x price model, evaluated with the floor
  feature set to each candidate. Only within the floor range observed for the
  segment; outside it, candidates are marked not evaluable.

Every result states its method, assumptions and data source.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..domain.capabilities import ReplayMode, replay_mode
from ..domain.dataset import Dataset
from ..domain.metrics import clean_float, compute_kpis, to_jsonable
from ..domain.policy import OBJECTIVE_PRESETS, CandidateEstimate, PolicyConstraints, recommend
from ..domain.replay import build_inputs, cluster_robust_se, replay
from ..domain.schema import DIMENSION_LABELS
from .analytics import apply_filters, data_source

Z95 = 1.959964
MAX_CANDIDATES = 80
MODEL_SAMPLE_ROWS = 20_000
MODEL_SUPPORT_BAND = 0.15  # observations within ±15% of a candidate floor "support" it


class SimulationUnsupported(ValueError):
    def __init__(self, message: str, requires: list[str] | None = None):
        super().__init__(message)
        self.requires = requires or []


@dataclass
class SimulationRequest:
    dataset_id: str
    filters: dict[str, list[str]] = field(default_factory=dict)
    current_floor: float | None = None
    candidate_floors: list[float] | None = None
    floor_range_min: float | None = None
    floor_range_max: float | None = None
    floor_range_step: float | None = None
    method: str = "auto"  # "auto" | "replay" | "model"
    model_id: str | None = None
    constraints: PolicyConstraints = field(default_factory=PolicyConstraints)


def segment_label(filters: dict[str, list[str]]) -> str:
    parts = [f"{DIMENSION_LABELS.get(k, k)}: {', '.join(v)}" for k, v in sorted(filters.items()) if v]
    return " · ".join(parts) if parts else "All inventory"


def candidate_grid(req: SimulationRequest, current: float, price_hint: float) -> list[float]:
    if req.candidate_floors:
        grid = sorted({round(float(f), 2) for f in req.candidate_floors if f is not None and f >= 0})
    else:
        lo = req.floor_range_min if req.floor_range_min is not None else 0.0
        hi = req.floor_range_max if req.floor_range_max is not None else max(current * 2.5, price_hint * 2, 0.5)
        if hi <= lo:
            raise ValueError("The floor range maximum must be greater than the minimum.")
        step = req.floor_range_step or max(round((hi - lo) / 40, 2), 0.01)
        if (hi - lo) / step > MAX_CANDIDATES * 5:
            raise ValueError(f"The range and step produce too many candidates (limit {MAX_CANDIDATES}).")
        grid = sorted({round(x, 2) for x in np.arange(lo, hi + step / 2, step)})
    if len(grid) > MAX_CANDIDATES:
        idx = np.linspace(0, len(grid) - 1, MAX_CANDIDATES).round().astype(int)
        grid = sorted({grid[i] for i in idx})
    grid = sorted(set(grid) | {round(current, 2)})
    return grid


def _replay_estimates(seg: pd.DataFrame, ds: Dataset, mode: ReplayMode, current: float,
                      grid: list[float]) -> tuple[CandidateEstimate, list[CandidateEstimate], dict]:
    inputs = build_inputs(seg, mode, ds.meta.auction_type)
    n = len(inputs)
    base = replay(inputs, current)
    b_rev = base.revenue
    b_rpm = float(b_rev.mean() * 1000)
    out: list[CandidateEstimate] = []
    baseline_est = None
    for f in grid:
        r = replay(inputs, f)
        evaluable = r.evaluable_share >= 0.99
        fill = float(r.filled.mean())
        price = r.price[r.filled]
        rpm = float(r.revenue.mean() * 1000)
        d = (r.revenue - b_rev) * 1000
        delta = float(d.mean())
        se = cluster_robust_se(d, inputs.cluster)
        fill_se = cluster_robust_se(r.filled.astype(float), inputs.cluster)
        pct = lambda x: (x / b_rpm * 100) if b_rpm > 0 else None  # noqa: E731
        notes = []
        if not evaluable:
            notes.append(f"{(1 - r.evaluable_share):.0%} of auctions have unobserved bids below their floor, so "
                         "this lower floor cannot be replayed.")
        est = CandidateEstimate(
            floor=f, fill_rate=fill, avg_cpm=clean_float(price.mean()) if len(price) else None, rpm=rpm,
            n_obs=n, support_obs=int(r.evaluable.sum()), evaluable=evaluable, delta_rpm=delta,
            delta_rpm_pct=clean_float(pct(delta)),
            delta_rpm_ci_low_pct=clean_float(pct(delta - Z95 * se)) if np.isfinite(se) else None,
            delta_rpm_ci_high_pct=clean_float(pct(delta + Z95 * se)) if np.isfinite(se) else None,
            delta_fill_pp=(fill - float(base.filled.mean())) * 100,
            fill_ci_half_width_pp=clean_float(Z95 * fill_se * 100), notes=notes,
        )
        out.append(est)
        if abs(f - current) < 1e-9:
            baseline_est = est
    assert baseline_est is not None
    # Reconciliation: replay at each auction's own historical floor vs what was recorded.
    recon = None
    if ds.meta.has("existing_floor_price") and ds.meta.revenue_available:
        hist = replay(inputs, np.nan_to_num(inputs.observed_floor, nan=current))
        obs_rpm = float(seg["revenue"].astype(float).mean() * 1000)
        obs_fill = float(seg["auction_filled"].astype(float).mean()) if "auction_filled" in seg else None
        rep_rpm = float(hist.revenue.mean() * 1000)
        recon = {
            "observed_rpm": clean_float(obs_rpm), "replayed_rpm": clean_float(rep_rpm),
            "observed_fill": clean_float(obs_fill), "replayed_fill": clean_float(hist.filled.mean()),
            "rpm_gap_pct": clean_float((rep_rpm - obs_rpm) / obs_rpm * 100) if obs_rpm else None,
            "note": "Replaying each auction at the floor it actually had should reproduce recorded outcomes. "
                    "A large gap means the replay rules (auction type, units, floor application) do not match "
                    "how these auctions actually cleared.",
        }
    return baseline_est, out, {"reconciliation": recon}


def _model_estimates(seg: pd.DataFrame, bundle: Any, current: float, grid: list[float],
                     ) -> tuple[CandidateEstimate, list[CandidateEstimate], dict]:
    sample = seg.sample(MODEL_SAMPLE_ROWS, random_state=0) if len(seg) > MODEL_SAMPLE_ROWS else seg
    floors = seg["existing_floor_price"].astype(float).dropna()
    lo, hi = float(floors.quantile(0.02)), float(floors.quantile(0.98))
    lo_ok, hi_ok = lo * (1 - MODEL_SUPPORT_BAND), hi * (1 + MODEL_SUPPORT_BAND)

    def est(f: float) -> tuple[float, float | None, float]:
        p = bundle.predict_fill(sample, f)
        price = bundle.predict_price(sample, f)
        if price is None:
            return float(p.mean()), None, float("nan")
        cond_cpm = float((p * price).sum() / p.sum()) if p.sum() > 0 else None
        return float(p.mean()), cond_cpm, float((p * price).mean())

    b_fill, b_cpm, b_rpm = est(current)
    out: list[CandidateEstimate] = []
    baseline_est = None
    for f in grid:
        fill, cpm, rpm = est(f)
        support = int(((floors >= f * (1 - MODEL_SUPPORT_BAND)) & (floors <= f * (1 + MODEL_SUPPORT_BAND))).sum())
        in_range = lo_ok <= f <= hi_ok
        notes = [] if in_range else [f"Outside the observed floor range for this segment ({lo:.2f}–{hi:.2f}); "
                                     "the model would be extrapolating."]
        delta = rpm - b_rpm
        e = CandidateEstimate(
            floor=f, fill_rate=fill, avg_cpm=clean_float(cpm), rpm=rpm, n_obs=len(seg), support_obs=support,
            evaluable=in_range and np.isfinite(rpm), delta_rpm=delta,
            delta_rpm_pct=clean_float(delta / b_rpm * 100) if b_rpm > 0 else None,
            delta_fill_pp=(fill - b_fill) * 100, notes=notes,
        )
        out.append(e)
        if abs(f - current) < 1e-9:
            baseline_est = e
    assert baseline_est is not None
    # The baseline itself is measured over the whole segment, not just near-floor support.
    baseline_est.support_obs = len(seg)
    baseline_est.evaluable = True
    return baseline_est, out, {"observed_floor_range": [clean_float(lo), clean_float(hi)]}


METHOD_TEXT = {
    "replay": {
        "label": "Offline bid replay",
        "description": "Each historical auction in the segment is re-run with the candidate floor applied, holding "
                       "every observed bid fixed. Under {auction} rules an auction fills when its highest bid is at "
                       "least the floor{price_rule}.",
        "assumptions": [
            "Bidders would have submitted the same bids under a different floor (no strategic response, no "
            "change in participation or bid shading).",
            "One floor applies uniformly to the whole segment.",
            "Confidence intervals treat days as independent clusters; they reflect sampling noise in the "
            "historical auctions, not uncertainty about bidder behaviour.",
        ],
    },
    "model": {
        "label": "Model-based estimate",
        "description": "A trained fill-probability model and a conditional price model predict, for each historical "
                       "auction in the segment, P(fill) and E[price | fill] with the floor feature set to the "
                       "candidate. Estimated RPM = mean over auctions of P(fill) × E[price | fill].",
        "assumptions": [
            "The model learned floor effects from historical floor variation, which can be confounded with other "
            "factors.",
            "No confidence interval is produced; the evidence rule falls back to the point estimate, and the "
            "Conservative objective therefore cannot recommend a change.",
            "Candidates outside the segment's observed floor range are not evaluated.",
        ],
    },
}


def run(ds: Dataset, req: SimulationRequest, model_lookup) -> dict[str, Any]:
    """``model_lookup(model_id | None) -> (record, bundle) | None`` supplies a trained model if needed."""
    filters = {k: v for k, v in (req.filters or {}).items() if v}
    seg = apply_filters(ds.table, filters)
    if seg.empty:
        raise ValueError("No auctions match the selected segment.")
    observed = compute_kpis(apply_filters(ds.measure_frame(), filters)).to_dict()

    mode, mode_reason = replay_mode(ds)
    method = req.method
    model_record = None
    bundle = None
    if method == "auto":
        method = "replay" if mode != ReplayMode.NONE else "model"
    if method == "replay" and mode == ReplayMode.NONE:
        raise SimulationUnsupported(f"Offline replay is not supported for this dataset: {mode_reason}",
                                    ["bid-level rows or highest/second-highest bids", "declared auction type"])
    if method == "model":
        found = model_lookup(req.model_id)
        if found is None:
            raise SimulationUnsupported(
                "No usable trained model for this dataset. " + (
                    f"Offline replay is also unavailable: {mode_reason} " if mode == ReplayMode.NONE else "") +
                "Train a model in the Model Lab (requires auction outcomes, floors and floor variation).",
                ["auction_filled", "existing_floor_price", "a trained model"])
        model_record, bundle = found
        if "existing_floor_price" not in seg.columns:
            raise SimulationUnsupported("Model-based simulation needs existing floor prices.", ["existing_floor_price"])

    if req.current_floor is not None:
        current = round(float(req.current_floor), 2)
    elif "existing_floor_price" in seg.columns and seg["existing_floor_price"].notna().any():
        current = round(float(seg["existing_floor_price"].median()), 2)
    else:
        raise ValueError("No floor is recorded for this segment; enter the current floor.")
    if current < 0:
        raise ValueError("The current floor cannot be negative.")
    price_hint = observed.get("avg_winning_cpm") or current or 1.0
    grid = candidate_grid(req, current, price_hint)

    if method == "replay":
        baseline, cands, extra = _replay_estimates(seg, ds, mode, current, grid)
        text = METHOD_TEXT["replay"]
        second = ds.meta.auction_type.value == "second_price"
        description = text["description"].format(
            auction="second-price" if second else "first-price",
            price_rule=" and clears at max(second-highest bid, floor)" if second else " and clears at the highest bid")
        method_info = {"method": "replay", "label": text["label"], "replay_mode": mode.value,
                       "description": description, "assumptions": list(text["assumptions"]),
                       "result_kind": "simulation"}
        if mode == ReplayMode.WINNING_BID_FIRST_PRICE or ds.meta.below_floor_bids_censored:
            method_info["assumptions"].append("Bids below the existing floor were not logged; lower floors are "
                                              "marked not evaluable.")
    else:
        baseline, cands, extra = _model_estimates(seg, bundle, current, grid)
        text = METHOD_TEXT["model"]
        method_info = {"method": "model", "label": text["label"], "description": text["description"],
                       "assumptions": list(text["assumptions"]), "result_kind": "model_prediction",
                       "model_id": model_record["model_id"], "model_version": model_record["version"]}

    limitations = []
    if ds.meta.is_synthetic:
        limitations.append("Demo data: results are an illustrative scenario, not a forecast for any "
                           "real publisher.")
    else:
        limitations.append("Estimates describe what the historical auctions imply under the stated assumptions; "
                           "they are not realised revenue. Validate with a controlled experiment.")
    assessments, rec = recommend(
        baseline=baseline, candidates=cands, constraints=req.constraints, segment=filters,
        segment_label=segment_label(filters), method=method_info, limitations=limitations,
    )
    return to_jsonable({
        "dataset_id": ds.meta.dataset_id,
        "data_source": data_source(ds),
        "result_kind": method_info["result_kind"],
        "segment": filters,
        "segment_label": segment_label(filters),
        "currency": ds.meta.currency,
        "observed": {k: clean_float(v) if k != "opportunities" else v for k, v in observed.items()},
        "current_floor": current,
        "method": method_info,
        "objective": OBJECTIVE_PRESETS[req.constraints.objective].to_dict(),
        "candidates": [a.to_dict() for a in assessments],
        "recommendation": rec.to_dict(),
        **extra,
    })
