import math

import numpy as np
import pandas as pd
import pytest

from app.domain import metrics as M
from app.domain.capabilities import capability_map
from app.domain.schema import Granularity, PriceBasis
from app.domain.units import PriceUnit, RevenueUnit, price_to_cpm, revenue_to_currency

from .conftest import make_dataset


def _auctions(filled, price, revenue=None, bids=None):
    n = len(filled)
    df = pd.DataFrame({
        "event_id": [f"e{i}" for i in range(n)],
        "auction_filled": filled,
        "clearing_price": price,
        "existing_floor_price": [0.5] * n,
    })
    if revenue is not None:
        df["revenue"] = revenue
    if bids is not None:
        df["bid_count"] = bids
    return df


def test_fill_rate_cpm_and_rpm():
    df = _auctions([True, True, False, False], [2.0, 4.0, np.nan, np.nan], [0.002, 0.004, 0.0, 0.0], [3, 2, 1, 0])
    k = M.compute_kpis(make_dataset(df).measure_frame())
    assert k.opportunities == 4
    assert k.fill_rate == pytest.approx(0.5)
    assert k.no_fill_rate == pytest.approx(0.5)
    assert k.avg_winning_cpm == pytest.approx(3.0)
    assert k.revenue == pytest.approx(0.006)
    # revenue per 1,000 opportunities = 0.006 / 4 * 1000
    assert k.rpm == pytest.approx(1.5)
    # identity RPM = fill x avg CPM when revenue is the price paid
    assert k.rpm == pytest.approx(k.fill_rate * k.avg_winning_cpm)
    assert k.avg_bids == pytest.approx(1.5)


def test_zero_opportunities_returns_none_not_zero():
    assert M.fill_rate(0, 0) is None
    assert M.revenue_per_mille(10.0, 0) is None
    assert M.avg_winning_cpm(0, 0) is None
    k = M.kpis_from_sums({"opportunities": 0, "filled": 0, "revenue": 0, "price_sum": 0, "price_n": 0})
    assert k.fill_rate is None and k.rpm is None and k.avg_winning_cpm is None


def test_missing_revenue_is_unavailable_not_zero():
    df = _auctions([True, False], [2.0, np.nan])  # no revenue column
    ds = make_dataset(df)
    k = M.compute_kpis(ds.measure_frame())
    assert k.revenue is None and k.rpm is None
    assert k.avg_winning_cpm == pytest.approx(2.0)
    assert not capability_map(ds)["revenue"].supported


def test_missing_prices_excluded_from_cpm_mean():
    df = _auctions([True, True, True], [2.0, np.nan, 4.0], [0.002, 0.0, 0.004])
    k = M.compute_kpis(make_dataset(df).measure_frame())
    assert k.avg_winning_cpm == pytest.approx(3.0)


def test_unit_conversion():
    s = pd.Series([0.0025])
    assert price_to_cpm(s, PriceUnit.PER_IMPRESSION).iloc[0] == pytest.approx(2.5)
    assert price_to_cpm(pd.Series([2_500_000.0]), PriceUnit.CPM_MICROS).iloc[0] == pytest.approx(2.5)
    assert price_to_cpm(pd.Series([250.0]), PriceUnit.CPM_MINOR).iloc[0] == pytest.approx(2.5)
    assert revenue_to_currency(pd.Series([2_000_000.0]), RevenueUnit.MICROS).iloc[0] == pytest.approx(2.0)
    assert revenue_to_currency(pd.Series([150.0]), RevenueUnit.MINOR).iloc[0] == pytest.approx(1.5)


def test_aggregate_dataset_metrics():
    df = pd.DataFrame({"placement_id": ["a", "b"], "opportunities": [1000.0, 3000.0],
                       "impressions": [800.0, 1500.0], "revenue": [1.6, 4.5]})
    ds = make_dataset(df, granularity=Granularity.AGGREGATE, price_basis=PriceBasis.REVENUE_PER_IMPRESSION)
    k = M.compute_kpis(ds.measure_frame())
    assert k.fill_rate == pytest.approx(2300 / 4000)
    assert k.rpm == pytest.approx(6.1 / 4000 * 1000)
    assert k.avg_winning_cpm == pytest.approx(6.1 / 2300 * 1000)
    g = M.grouped_kpis(ds.measure_frame(), "placement_id").set_index("placement_id")
    assert g.loc["a", "rpm"] == pytest.approx(1.6)
    assert math.isnan(g.loc["a", "avg_bids"])


def test_to_jsonable_handles_numpy():
    out = M.to_jsonable({"a": np.bool_(True), "b": np.int64(3), "c": np.float64("nan"), "d": [np.float32(1.5)]})
    assert out == {"a": True, "b": 3, "c": None, "d": [1.5]}
