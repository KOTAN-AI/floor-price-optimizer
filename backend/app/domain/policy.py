"""Policy engine: turn candidate-floor estimates into a structured recommendation.

Model-agnostic by design. It consumes :class:`CandidateEstimate` objects -- from
bid replay, an ML model, or a customer's own algorithm -- and applies explicit
constraints. It never relaxes a constraint to find an answer: if nothing
qualifies, it recommends keeping the baseline floor.

Objective = maximise estimated revenue per 1,000 opportunities (RPM), never CPM
alone. The three objectives differ only in the constraints and the strength of
evidence they require, as defined in ``OBJECTIVE_PRESETS``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum

HARD_MAX_FILL_DECLINE_PP = 25.0  # safety cap no objective or user setting can exceed
FLOAT_TOL = 1e-9


class Objective(str, Enum):
    CONSERVATIVE = "conservative"
    BALANCED = "balanced"
    AGGRESSIVE = "aggressive"


class EvidenceRule(str, Enum):
    CI_LOWER_POSITIVE = "ci_lower_positive"  # lower 95% bound of ΔRPM must be > 0
    MIN_UPLIFT = "min_uplift"  # point estimate ΔRPM >= min_uplift_pct
    POSITIVE = "positive"  # point estimate ΔRPM > 0


@dataclass(frozen=True)
class ObjectivePreset:
    objective: Objective
    label: str
    summary: str
    max_fill_decline_pp: float
    max_floor_change_pct: float
    evidence_rule: EvidenceRule
    min_uplift_pct: float = 0.0

    def to_dict(self) -> dict:
        d = asdict(self)
        d["objective"] = self.objective.value
        d["evidence_rule"] = self.evidence_rule.value
        return d


OBJECTIVE_PRESETS: dict[Objective, ObjectivePreset] = {
    Objective.CONSERVATIVE: ObjectivePreset(
        Objective.CONSERVATIVE, "Conservative",
        "Maximise RPM while keeping fill within 2 pp of baseline, moving the floor at most 20%, "
        "and only when the 95% interval of the RPM change is entirely above zero.",
        max_fill_decline_pp=2.0, max_floor_change_pct=20.0,
        evidence_rule=EvidenceRule.CI_LOWER_POSITIVE,
    ),
    Objective.BALANCED: ObjectivePreset(
        Objective.BALANCED, "Balanced",
        "Maximise RPM subject to at most a 5 pp fill decline and a 40% floor move; the estimated "
        "RPM gain must be at least +1%.",
        max_fill_decline_pp=5.0, max_floor_change_pct=40.0,
        evidence_rule=EvidenceRule.MIN_UPLIFT, min_uplift_pct=1.0,
    ),
    Objective.AGGRESSIVE: ObjectivePreset(
        Objective.AGGRESSIVE, "Aggressive",
        "Maximise RPM accepting up to a 12 pp fill decline and a 100% floor move; any positive "
        f"estimated gain qualifies. Hard limit: fill may never fall more than {HARD_MAX_FILL_DECLINE_PP:.0f} pp.",
        max_fill_decline_pp=12.0, max_floor_change_pct=100.0,
        evidence_rule=EvidenceRule.POSITIVE,
    ),
}


@dataclass
class PolicyConstraints:
    objective: Objective = Objective.BALANCED
    min_fill_rate: float = 0.0  # absolute, 0..1
    max_fill_decline_pp: float | None = None  # None -> objective preset
    max_floor_change_pct: float | None = None  # None -> objective preset
    max_floor_change_abs: float | None = None  # optional absolute CPM cap
    floor_min: float = 0.0
    floor_max: float | None = None
    min_observations: int = 1000

    def effective(self) -> dict:
        preset = OBJECTIVE_PRESETS[Objective(self.objective)]
        decline = preset.max_fill_decline_pp if self.max_fill_decline_pp is None else self.max_fill_decline_pp
        return {
            "objective": Objective(self.objective).value,
            "min_fill_rate": self.min_fill_rate,
            "max_fill_decline_pp": min(decline, HARD_MAX_FILL_DECLINE_PP),
            "max_fill_decline_capped": decline > HARD_MAX_FILL_DECLINE_PP,
            "max_floor_change_pct": (preset.max_floor_change_pct if self.max_floor_change_pct is None
                                     else self.max_floor_change_pct),
            "max_floor_change_abs": self.max_floor_change_abs,
            "floor_min": self.floor_min,
            "floor_max": self.floor_max,
            "min_observations": self.min_observations,
            "evidence_rule": preset.evidence_rule.value,
            "min_uplift_pct": preset.min_uplift_pct,
        }


@dataclass
class CandidateEstimate:
    floor: float
    fill_rate: float
    avg_cpm: float | None
    rpm: float
    n_obs: int  # observations in the evaluated segment
    support_obs: int  # observations that directly support this floor's estimate
    evaluable: bool = True
    delta_rpm: float = 0.0
    delta_rpm_pct: float | None = None
    delta_rpm_ci_low_pct: float | None = None
    delta_rpm_ci_high_pct: float | None = None
    delta_fill_pp: float = 0.0
    fill_ci_half_width_pp: float | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Violation:
    code: str
    message: str


@dataclass
class CandidateAssessment:
    estimate: CandidateEstimate
    is_baseline: bool
    violations: list[Violation]
    meets_constraints: bool
    meets_evidence: bool
    eligible: bool

    def to_dict(self) -> dict:
        return {
            **self.estimate.to_dict(),
            "is_baseline": self.is_baseline,
            "violations": [asdict(v) for v in self.violations],
            "meets_constraints": self.meets_constraints,
            "meets_evidence": self.meets_evidence,
            "eligible": self.eligible,
        }


@dataclass
class Recommendation:
    segment: dict
    segment_label: str
    current_floor: float
    recommended_floor: float
    action: str  # "change_floor" | "retain_baseline"
    objective: str
    constraints: dict
    baseline: dict
    expected: dict
    evidence: dict
    reason: str
    fallback: str
    limitations: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def _fmt_money(x: float | None) -> str:
    return "n/a" if x is None else f"{x:,.3f}"


def _assess(est: CandidateEstimate, baseline: CandidateEstimate, current_floor: float,
            eff: dict, is_baseline: bool) -> CandidateAssessment:
    v: list[Violation] = []
    f = est.floor
    if not est.evaluable:
        v.append(Violation("not_evaluable", "Outcome cannot be determined from the available data."))
    if f < eff["floor_min"] - FLOAT_TOL or (eff["floor_max"] is not None and f > eff["floor_max"] + FLOAT_TOL):
        v.append(Violation("outside_floor_bounds",
                           f"Floor {f:.2f} is outside the allowed bounds."))
    change = abs(f - current_floor)
    if current_floor > 0 and change / current_floor * 100 > eff["max_floor_change_pct"] + FLOAT_TOL:
        v.append(Violation("floor_change_too_large",
                           f"Moves the floor {change / current_floor * 100:.1f}% "
                           f"(limit {eff['max_floor_change_pct']:.0f}%)."))
    if eff["max_floor_change_abs"] is not None and change > eff["max_floor_change_abs"] + FLOAT_TOL:
        v.append(Violation("floor_change_too_large",
                           f"Moves the floor by {change:.2f} (limit {eff['max_floor_change_abs']:.2f})."))
    if est.fill_rate < eff["min_fill_rate"] - FLOAT_TOL:
        v.append(Violation("fill_below_minimum",
                           f"Estimated fill {est.fill_rate:.1%} is below the {eff['min_fill_rate']:.1%} minimum."))
    decline_pp = (baseline.fill_rate - est.fill_rate) * 100
    if decline_pp > eff["max_fill_decline_pp"] + FLOAT_TOL:
        v.append(Violation("fill_decline_too_large",
                           f"Fill falls {decline_pp:.1f} pp (limit {eff['max_fill_decline_pp']:.1f} pp)."))
    if est.support_obs < eff["min_observations"]:
        v.append(Violation("insufficient_support",
                           f"{est.support_obs:,} supporting observations "
                           f"(minimum {eff['min_observations']:,})."))
    meets_constraints = not v

    if is_baseline:
        meets_evidence = True
    else:
        rule = EvidenceRule(eff["evidence_rule"])
        pct = est.delta_rpm_pct
        if rule == EvidenceRule.CI_LOWER_POSITIVE:
            meets_evidence = est.delta_rpm_ci_low_pct is not None and est.delta_rpm_ci_low_pct > 0
        elif rule == EvidenceRule.MIN_UPLIFT:
            meets_evidence = pct is not None and pct >= eff["min_uplift_pct"]
        else:
            meets_evidence = est.delta_rpm > FLOAT_TOL
    return CandidateAssessment(est, is_baseline, v, meets_constraints, meets_evidence,
                               eligible=meets_constraints and meets_evidence and not is_baseline)


def _evidence_phrase(eff: dict) -> str:
    rule = EvidenceRule(eff["evidence_rule"])
    if rule == EvidenceRule.CI_LOWER_POSITIVE:
        return "the 95% interval of the RPM change lies entirely above zero"
    if rule == EvidenceRule.MIN_UPLIFT:
        return f"the estimated RPM gain is at least +{eff['min_uplift_pct']:.0f}%"
    return "the estimated RPM change is positive"


def recommend(
    *,
    baseline: CandidateEstimate,
    candidates: list[CandidateEstimate],
    constraints: PolicyConstraints,
    segment: dict,
    segment_label: str,
    method: dict,
    limitations: list[str] | None = None,
) -> tuple[list[CandidateAssessment], Recommendation]:
    """Pick the highest-RPM candidate that satisfies every constraint.

    Deterministic: ties on RPM go to the floor closest to the current floor,
    then to the lower floor.
    """
    eff = constraints.effective()
    current = baseline.floor
    limitations = list(limitations or [])
    assessments = [
        _assess(c, baseline, current, eff, is_baseline=abs(c.floor - current) < FLOAT_TOL)
        for c in sorted(candidates, key=lambda c: c.floor)
    ]
    if not any(a.is_baseline for a in assessments):
        assessments.append(_assess(baseline, baseline, current, eff, True))
        assessments.sort(key=lambda a: a.estimate.floor)

    def pick(pool: list[CandidateAssessment]) -> CandidateAssessment | None:
        if not pool:
            return None
        return sorted(pool, key=lambda a: (-round(a.estimate.rpm, 12),
                                           abs(a.estimate.floor - current), a.estimate.floor))[0]

    eligible = [a for a in assessments if a.eligible]
    best_any = pick([a for a in assessments if a.estimate.evaluable and not a.is_baseline])
    chosen = pick(eligible)
    if eff["max_fill_decline_capped"]:
        limitations.append(f"Requested fill-decline limit exceeds the hard safety limit; "
                           f"{HARD_MAX_FILL_DECLINE_PP:.0f} pp was applied.")
    if baseline.fill_rate < eff["min_fill_rate"]:
        limitations.append(f"The current floor already misses the minimum fill rate "
                           f"({baseline.fill_rate:.1%} < {eff['min_fill_rate']:.1%}).")

    baseline_dict = {
        "floor": current, "fill_rate": baseline.fill_rate, "avg_cpm": baseline.avg_cpm,
        "rpm": baseline.rpm, "n_obs": baseline.n_obs,
    }
    fallback = (f"If the recommendation cannot be served or a guardrail is breached, the floor "
                f"reverts to the baseline {current:.2f}.")
    evidence = {"method": method.get("method"), "method_label": method.get("label"),
                "n_obs": baseline.n_obs, "candidates_evaluated": len(assessments),
                "candidates_eligible": len(eligible)}

    if baseline.n_obs < eff["min_observations"]:
        reason = (f"Insufficient evidence: the segment has {baseline.n_obs:,} observations, below the "
                  f"minimum of {eff['min_observations']:,}. Keeping the current floor.")
        rec = Recommendation(segment, segment_label, current, current, "retain_baseline",
                             eff["objective"], eff, baseline_dict, baseline_dict, evidence,
                             reason, fallback, limitations)
        return assessments, rec

    if chosen is None:
        blockers: dict[str, int] = {}
        for a in assessments:
            if a.is_baseline:
                continue
            for viol in a.violations:
                blockers[viol.code] = blockers.get(viol.code, 0) + 1
            if a.meets_constraints and not a.meets_evidence:
                blockers["evidence_too_weak"] = blockers.get("evidence_too_weak", 0) + 1
        detail = ", ".join(f"{k.replace('_', ' ')}: {n}" for k, n in sorted(blockers.items()))
        reason = ("No candidate floor satisfies every constraint with sufficient estimated improvement "
                  f"(required: {_evidence_phrase(eff)}). Keeping the current floor {current:.2f}. "
                  f"Candidates excluded by — {detail or 'no alternatives evaluated'}.")
        if best_any is not None and best_any.estimate.rpm > baseline.rpm:
            reason += (f" The highest-RPM candidate overall ({best_any.estimate.floor:.2f}, "
                       f"{best_any.estimate.delta_rpm_pct:+.1f}%) was excluded: "
                       + (" ".join(v.message for v in best_any.violations)
                          or f"evidence too weak ({_evidence_phrase(eff)} is not met).")
                       if best_any.estimate.delta_rpm_pct is not None else "")
        rec = Recommendation(segment, segment_label, current, current, "retain_baseline",
                             eff["objective"], eff, baseline_dict, baseline_dict, evidence,
                             reason, fallback, limitations)
        return assessments, rec

    e = chosen.estimate
    ci = ""
    if e.delta_rpm_ci_low_pct is not None and e.delta_rpm_ci_high_pct is not None:
        ci = f", 95% CI {e.delta_rpm_ci_low_pct:+.1f}% to {e.delta_rpm_ci_high_pct:+.1f}%"
    reason = (
        f"Floor {e.floor:.2f} (from {current:.2f}) has the highest estimated revenue per 1,000 "
        f"opportunities among {len(eligible)} eligible of {len(assessments) - 1} alternative candidates: "
        f"{_fmt_money(e.rpm)} vs {_fmt_money(baseline.rpm)} ({e.delta_rpm_pct:+.1f}%{ci}). "
        + (f"Estimated fill rises {e.delta_fill_pp:.1f} pp ({baseline.fill_rate:.1%} → {e.fill_rate:.1%}), "
           if e.delta_fill_pp >= 0 else
           f"Estimated fill falls {-e.delta_fill_pp:.1f} pp ({baseline.fill_rate:.1%} → {e.fill_rate:.1%}), within "
           f"the {eff['max_fill_decline_pp']:.1f} pp limit, ")
        + f"and {_evidence_phrase(eff)}."
    )
    if best_any is not None and best_any is not chosen and best_any.estimate.rpm > e.rpm + FLOAT_TOL:
        why = " ".join(v.message for v in best_any.violations) or (
            f"evidence too weak ({_evidence_phrase(eff)} is not met)")
        reason += (f" The highest-RPM candidate overall ({best_any.estimate.floor:.2f}, "
                   f"{best_any.estimate.delta_rpm_pct:+.1f}%) was excluded: {why}")
    expected = {"floor": e.floor, "fill_rate": e.fill_rate, "avg_cpm": e.avg_cpm, "rpm": e.rpm,
                "delta_rpm": e.delta_rpm, "delta_rpm_pct": e.delta_rpm_pct,
                "delta_rpm_ci_low_pct": e.delta_rpm_ci_low_pct,
                "delta_rpm_ci_high_pct": e.delta_rpm_ci_high_pct, "delta_fill_pp": e.delta_fill_pp}
    rec = Recommendation(segment, segment_label, current, e.floor, "change_floor", eff["objective"],
                         eff, baseline_dict, expected, evidence, reason, fallback, limitations)
    return assessments, rec
