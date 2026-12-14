import pandas as pd
import pytest

from app.domain.schema import Granularity, PriceBasis
from app.modeling.evaluation import calibration_table, classification_metrics
from app.modeling.split import chronological_split
from app.modeling.training import TrainingParams, readiness, train
from app.services import models as model_service
from app.storage.store import Storage

import numpy as np

from .conftest import make_dataset


def test_chronological_split_has_no_overlap(synthetic_ds):
    t = synthetic_ds.table
    s = chronological_split(t, 0.2)
    assert s.strategy == "chronological"
    assert t.loc[s.train_idx, "event_timestamp"].max() < t.loc[s.valid_idx, "event_timestamp"].min()
    assert len(s.valid_idx) == pytest.approx(0.2 * len(t), rel=0.02)


def test_random_split_flagged_without_timestamps(synthetic_ds):
    s = chronological_split(synthetic_ds.table.drop(columns=["event_timestamp"]), 0.2)
    assert s.strategy == "random" and s.warning


def test_insufficient_data_is_reported_not_faked():
    small = pd.DataFrame({"auction_filled": [True, False] * 100, "existing_floor_price": [1.0] * 200})
    ds = make_dataset(small)
    ok, reasons = readiness(ds)
    assert not ok and any("at least" in r for r in reasons)
    out = train(ds, TrainingParams())
    assert out.status == "insufficient_data" and out.artifact is None


def test_aggregate_data_cannot_train():
    agg = pd.DataFrame({"opportunities": [10.0], "impressions": [5.0], "revenue": [1.0]})
    ds = make_dataset(agg, granularity=Granularity.AGGREGATE, price_basis=PriceBasis.REVENUE_PER_IMPRESSION)
    assert train(ds, TrainingParams()).status == "insufficient_data"


def test_metric_calculations():
    y = np.array([1, 0, 1, 1])
    p = np.array([0.9, 0.1, 0.8, 0.7])
    m = classification_metrics(y, p, reference_rate=0.75)
    assert m["brier"] == pytest.approx(np.mean((p - y) ** 2))
    assert m["log_loss"] < m["reference_log_loss"]
    assert m["auc"] == pytest.approx(1.0)
    cal = calibration_table(y, p)
    assert sum(r["n"] for r in cal) == 4


def test_training_produces_real_metrics(synthetic_ds):
    out = train(synthetic_ds, TrainingParams(max_iter=60))
    assert out.status == "trained"
    r = out.record
    fm = r["fill_model"]["families"]
    assert set(fm) == {"logistic", "gbdt"}
    assert r["fill_model"]["selected"] in fm
    assert r["validation"]["strategy"] == "chronological"
    assert r["validation"]["valid_rows"] > 0
    assert fm["gbdt"]["log_loss"] < fm["gbdt"]["reference_log_loss"]  # beats predicting the base rate
    bundle = out.artifact["bundle"]
    seg = synthetic_ds.table.head(500)
    p_lo, p_hi = bundle.predict_fill(seg, 0.2).mean(), bundle.predict_fill(seg, 3.0).mean()
    assert p_hi <= p_lo  # monotone: higher floor never raises fill


def test_training_failure_is_recorded(tmp_path, synthetic_ds, monkeypatch):
    store = Storage(tmp_path).for_tenant("demo")

    def boom(*a, **k):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(model_service, "train", boom)
    rec = model_service.train_model(store, synthetic_ds, TrainingParams())
    assert rec["status"] == "failed" and "simulated failure" in rec["message"]
    assert rec["version"] == 0 and not rec["usable_for_simulation"]
    assert store.list_models()[0]["status"] == "failed"
