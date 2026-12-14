import numpy as np
import pandas as pd
import pytest

from app.domain.capabilities import ReplayMode, capability_map, replay_mode
from app.domain.policy import Objective, PolicyConstraints
from app.domain.replay import build_inputs, cluster_robust_se, replay
from app.domain.schema import AuctionType, PriceBasis
from app.domain.synthetic import SYNTHETIC_LABEL, SyntheticConfig, generate
from app.services import simulation as sim

from .conftest import make_dataset


def test_second_price_replay_rules():
    t = pd.DataFrame({"highest_bid_price": [3.0, 2.0, np.nan, 1.5], "second_highest_bid_price": [1.0, np.nan, np.nan, 1.4],
                      "bid_count": [2, 1, 0, 2], "auction_filled": [True, True, False, True],
                      "existing_floor_price": [0.5] * 4})
    inp = build_inputs(t, ReplayMode.TOP_TWO_BIDS, AuctionType.SECOND_PRICE)
    r = replay(inp, 1.8)
    assert r.filled.tolist() == [True, True, False, False]
    assert r.price[0] == 1.8 and r.price[1] == 1.8  # floor binds
    r = replay(inp, 0.5)
    assert r.price[0] == 1.0 and r.price[1] == 0.5 and r.price[3] == 1.4
    assert r.revenue[0] == pytest.approx(0.001)


def test_first_price_replay_rules():
    t = pd.DataFrame({"highest_bid_price": [3.0, 1.0], "bid_count": [1, 1], "auction_filled": [True, True],
                      "existing_floor_price": [0.5, 0.5]})
    r = replay(build_inputs(t, ReplayMode.TOP_TWO_BIDS, AuctionType.FIRST_PRICE), 2.0)
    assert r.filled.tolist() == [True, False] and r.price[0] == 3.0


def test_censored_bids_block_lower_floors():
    # Unfilled auctions with bids but no logged highest bid: cannot evaluate lower floors.
    t = pd.DataFrame({"highest_bid_price": [3.0, np.nan], "second_highest_bid_price": [2.0, np.nan],
                      "bid_count": [2, 2], "auction_filled": [True, False], "existing_floor_price": [1.0, 1.0]})
    inp = build_inputs(t, ReplayMode.TOP_TWO_BIDS, AuctionType.SECOND_PRICE)
    assert replay(inp, 0.5).evaluable.tolist() == [True, False]
    assert replay(inp, 1.5).evaluable.all()


def test_replay_reconciles_with_synthetic_history(synthetic_ds):
    seg = synthetic_ds.table
    inp = build_inputs(seg, ReplayMode.FULL_BIDS, AuctionType.SECOND_PRICE)
    hist = replay(inp, inp.observed_floor)
    assert hist.filled.mean() == pytest.approx(seg["auction_filled"].mean())
    assert hist.revenue.sum() == pytest.approx(seg["revenue"].sum(), rel=1e-9)


def test_cluster_se_basic():
    x = np.array([1.0, 2.0, 3.0, 4.0])
    assert cluster_robust_se(x, np.zeros(4, dtype=int)) == pytest.approx(x.std(ddof=1) / 2)
    assert np.isfinite(cluster_robust_se(x, np.array([0, 0, 1, 1])))


def test_simulation_end_to_end_and_deterministic(synthetic_ds):
    req = sim.SimulationRequest(dataset_id="ds_test", filters={"placement_id": ["nw-article-native"]},
                                constraints=PolicyConstraints(objective=Objective.BALANCED))
    r1 = sim.run(synthetic_ds, req, lambda _: None)
    r2 = sim.run(synthetic_ds, req, lambda _: None)
    assert r1 == r2
    assert r1["method"]["method"] == "replay"
    assert r1["result_kind"] == "simulation"
    assert r1["data_source"]["detail"] == SYNTHETIC_LABEL
    assert r1["reconciliation"]["rpm_gap_pct"] == pytest.approx(0.0, abs=1e-6)
    rec = r1["recommendation"]
    cands = {c["floor"]: c for c in r1["candidates"]}
    assert any(c["is_baseline"] for c in r1["candidates"])
    if rec["action"] == "change_floor":
        chosen = cands[rec["recommended_floor"]]
        assert chosen["eligible"]
        assert all(c["rpm"] <= chosen["rpm"] + 1e-12 for c in r1["candidates"] if c["eligible"])


def test_objectives_change_constraints(synthetic_ds):
    out = {}
    for obj in Objective:
        req = sim.SimulationRequest(dataset_id="x", filters={"placement_id": ["nw-article-native"]},
                                    constraints=PolicyConstraints(objective=obj))
        out[obj] = sim.run(synthetic_ds, req, lambda _: None)["recommendation"]
    assert out[Objective.CONSERVATIVE]["constraints"]["max_fill_decline_pp"] == 2.0
    assert out[Objective.AGGRESSIVE]["constraints"]["max_floor_change_pct"] == 100.0
    moves = {o: abs(r["recommended_floor"] - r["current_floor"]) for o, r in out.items()}
    assert moves[Objective.CONSERVATIVE] <= moves[Objective.AGGRESSIVE] + 1e-9


def test_unsupported_data_is_reported():
    a, _ = generate(SyntheticConfig(n_events=2000, n_days=7))
    # Winning prices only, second-price: replay impossible and there is no model.
    t = a.drop(columns=["highest_bid_price", "second_highest_bid_price", "bid_count"])
    ds = make_dataset(t, auction_type=AuctionType.SECOND_PRICE)
    mode, why = replay_mode(ds)
    assert mode == ReplayMode.NONE
    caps = capability_map(ds)
    assert not caps["floor_replay"].supported
    assert not caps["bid_landscape"].supported
    with pytest.raises(sim.SimulationUnsupported):
        sim.run(ds, sim.SimulationRequest(dataset_id="x"), lambda _: None)


def test_unknown_auction_type_blocks_replay(synthetic_ds):
    ds = make_dataset(synthetic_ds.table, synthetic_ds.bids, auction_type=AuctionType.UNKNOWN)
    assert replay_mode(ds)[0] == ReplayMode.NONE


def test_candidate_grid_includes_current_and_respects_limit():
    req = sim.SimulationRequest(dataset_id="x", floor_range_min=0, floor_range_max=10, floor_range_step=0.01)
    with pytest.raises(ValueError):
        sim.candidate_grid(req, 1.23, 2.0)
    req = sim.SimulationRequest(dataset_id="x", candidate_floors=[0.5, 1.0, 2.0])
    assert 1.23 in sim.candidate_grid(req, 1.23, 2.0)
