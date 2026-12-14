import pandas as pd
import pytest

from app.services import experiments as E


def cfg(**kw):
    base = dict(name="t", dataset_id="ds_test", filters={"placement_id": ["nw-article-native"]},
                baseline_floor=1.2, treatment_floor=1.0)
    base.update(kw)
    return E.ExperimentConfig(**base)


@pytest.mark.parametrize("alloc", [0.0, -0.1, 0.51, 1.0])
def test_allocation_validation(alloc):
    with pytest.raises(ValueError):
        cfg(treatment_allocation=alloc).validate()


def test_other_validation():
    with pytest.raises(ValueError):
        cfg(treatment_floor=1.2).validate()
    with pytest.raises(ValueError):
        cfg(start_date="2026-08-10", end_date="2026-08-01").validate()
    cfg().validate()


def test_assignment_is_deterministic_and_separated():
    ids = pd.Series([f"e{i}" for i in range(50_000)])
    a = E.assign_arms(ids, "salt", 0.05)
    b = E.assign_arms(ids, "salt", 0.05)
    assert (a == b).all()
    assert a.mean() == pytest.approx(0.05, abs=0.005)
    c = E.assign_arms(ids, "other", 0.05)
    assert (a != c).any()  # salts give independent assignments


def test_assignment_independent_of_attributes(synthetic_ds):
    t = synthetic_ds.table
    treat = E.assign_arms(t["event_id"], "x", 0.2)
    shares = pd.Series(treat).groupby(t["device_type"].to_numpy()).mean()
    assert (shares.sub(0.2).abs() < 0.03).all()


def test_required_sample():
    n = E.required_sample(sigma=1.0, mu=1.0, mde_pct=10, allocation=0.5)
    assert n == pytest.approx(4 * 7.849 / 0.01, rel=0.01)
    assert E.required_sample(1.0, 0.0, 10, 0.5) is None
    assert E.required_sample(1.0, 1.0, 10, 0.05) > n  # smaller allocations need more traffic


def test_simulated_experiment_has_no_fabricated_significance(synthetic_ds):
    out = E.simulate(synthetic_ds, cfg(treatment_allocation=0.05))
    assert out["result_kind"] == "simulated_experiment"
    assert "not live traffic" in out["label"]
    t = out["arms"]["treatment"]["auctions"]
    c = out["arms"]["control"]["auctions"]
    assert t > 0 and c > 0
    assert not out["srm"]["mismatch"]
    p = out["rpm_difference"]["p_value"]
    if p is not None and p >= 0.05:
        assert "distinguishable from zero" not in out["conclusion"]
    if p is not None and p < 0.05:
        assert "statistically distinguishable" in out["conclusion"]


def test_large_effect_is_significant_even_when_underpowered_for_mde(synthetic_ds):
    rb = E.RollbackConditions(min_samples_before_check=10**7)
    out = E.simulate(synthetic_ds, cfg(baseline_floor=1.0, treatment_floor=4.0, treatment_allocation=0.3, rollback=rb,
                                       minimum_detectable_effect_pct=0.5))
    assert out["rpm_difference"]["p_value"] < 0.05
    assert "statistically distinguishable" in out["conclusion"]


def test_guardrail_triggers_simulated_rollback(synthetic_ds):
    rb = E.RollbackConditions(min_fill_rate=0.5, max_revenue_decline_pct=5, min_samples_before_check=100)
    out = E.simulate(synthetic_ds, cfg(baseline_floor=1.0, treatment_floor=4.0, treatment_allocation=0.3, rollback=rb))
    g = out["guardrails"]
    assert g["rollback_triggered"]
    assert "Simulated rollback" in g["action"] and "No external auction system" in g["action"]


def test_guardrails_not_evaluated_below_min_samples(synthetic_ds):
    rb = E.RollbackConditions(min_fill_rate=0.99, min_samples_before_check=10**7)
    out = E.simulate(synthetic_ds, cfg(rollback=rb))
    assert not out["guardrails"]["rollback_triggered"]
    assert "never evaluated" in out["guardrails"]["action"]


def test_observed_experiments_from_labels(synthetic_ds):
    out = E.observed_experiments(synthetic_ds)
    assert out["available"]
    exp = out["experiments"][0]
    arms = {a["arm"]: a for a in exp["arms"]}
    assert arms["control"]["is_control"]
    assert "rpm_vs_control_pct" in arms["floor-up-25"]
