from app.domain.policy import (
    HARD_MAX_FILL_DECLINE_PP,
    CandidateEstimate,
    Objective,
    PolicyConstraints,
    recommend,
)


def est(floor, fill, cpm, base_rpm=None, n=5000, support=None, ci=None, evaluable=True, base_fill=0.8):
    rpm = fill * cpm
    delta = rpm - (base_rpm if base_rpm is not None else rpm)
    pct = delta / base_rpm * 100 if base_rpm else 0.0
    lo, hi = ci if ci else (pct - 1, pct + 1)
    return CandidateEstimate(floor=floor, fill_rate=fill, avg_cpm=cpm, rpm=rpm, n_obs=n,
                             support_obs=support if support is not None else n, evaluable=evaluable,
                             delta_rpm=delta, delta_rpm_pct=pct, delta_rpm_ci_low_pct=lo, delta_rpm_ci_high_pct=hi,
                             delta_fill_pp=(fill - base_fill) * 100)


BASE = est(1.0, 0.80, 2.0)  # RPM 1.6
B = BASE.rpm


def run(cands, **kw):
    return recommend(baseline=BASE, candidates=[BASE, *cands], constraints=PolicyConstraints(**kw),
                     segment={}, segment_label="test", method={"method": "replay"})


def test_revenue_per_opportunity_not_cpm_drives_choice():
    high_cpm = est(1.3, 0.40, 3.5, B)  # CPM 3.5 but RPM 1.40 (< baseline)
    better_rpm = est(1.1, 0.78, 2.2, B)  # CPM 2.2, RPM 1.716
    _, rec = run([high_cpm, better_rpm], objective=Objective.AGGRESSIVE, max_fill_decline_pp=50)
    assert rec.recommended_floor == 1.1


def test_minimum_fill_honored():
    c = est(1.2, 0.70, 2.5, B)  # RPM 1.75, fill 70%
    _, rec = run([c], objective=Objective.AGGRESSIVE, min_fill_rate=0.75)
    assert rec.action == "retain_baseline"
    assert "fill below minimum" in rec.reason


def test_max_floor_change_honored():
    c = est(2.0, 0.78, 2.6, B)  # +100% floor move, better RPM
    _, rec = run([c], objective=Objective.BALANCED)  # 40% limit
    assert rec.action == "retain_baseline"
    _, rec = run([c], objective=Objective.BALANCED, max_floor_change_pct=150)
    assert rec.recommended_floor == 2.0


def test_fill_decline_limit_and_hard_cap():
    c = est(1.3, 0.60, 3.0, B)  # fill falls 20 pp, RPM 1.8
    _, rec = run([c], objective=Objective.AGGRESSIVE)  # 12 pp limit
    assert rec.action == "retain_baseline"
    assess, rec = run([c], objective=Objective.AGGRESSIVE, max_fill_decline_pp=90)
    assert rec.constraints["max_fill_decline_pp"] == HARD_MAX_FILL_DECLINE_PP
    assert rec.recommended_floor == 1.3  # 20 pp is within the 25 pp hard cap
    assert any("hard safety limit" in x for x in rec.limitations)


def test_insufficient_evidence_falls_back_to_baseline():
    small_base = est(1.0, 0.8, 2.0, n=300)
    c = est(1.2, 0.79, 2.4, B, n=300)
    _, rec = recommend(baseline=small_base, candidates=[c], constraints=PolicyConstraints(min_observations=1000),
                       segment={}, segment_label="t", method={})
    assert rec.action == "retain_baseline" and rec.recommended_floor == 1.0
    assert "Insufficient evidence" in rec.reason


def test_unsupported_candidate_is_excluded():
    c = est(1.2, 0.79, 2.4, B, support=50)
    _, rec = run([c], objective=Objective.AGGRESSIVE)
    assert rec.action == "retain_baseline"
    c2 = est(1.1, 0.79, 2.3, B, evaluable=False)
    assess, rec = run([c2], objective=Objective.AGGRESSIVE)
    assert rec.action == "retain_baseline"
    assert any(v.code == "not_evaluable" for a in assess for v in a.violations)


def test_no_feasible_candidate_is_explicit():
    worse = est(1.2, 0.75, 2.0, B)
    _, rec = run([worse], objective=Objective.BALANCED)
    assert rec.action == "retain_baseline"
    assert rec.recommended_floor == BASE.floor
    assert "No candidate floor satisfies" in rec.reason


def test_conservative_requires_ci_above_zero():
    c = est(1.1, 0.80, 2.1, B, ci=(-0.5, 12.0))  # positive point estimate, CI crosses zero
    _, rec = run([c], objective=Objective.CONSERVATIVE)
    assert rec.action == "retain_baseline"
    c = est(1.1, 0.80, 2.1, B, ci=(0.5, 12.0))
    _, rec = run([c], objective=Objective.CONSERVATIVE)
    assert rec.recommended_floor == 1.1


def test_deterministic_with_tie_break():
    a = est(1.2, 0.80, 2.2, B)
    b = est(0.8, 0.80, 2.2, B)  # identical RPM, same distance from 1.0
    r1 = run([a, b], objective=Objective.AGGRESSIVE)[1]
    r2 = run([b, a], objective=Objective.AGGRESSIVE)[1]
    assert r1.to_dict() == r2.to_dict()
    assert r1.recommended_floor == 0.8  # tie -> lower floor
