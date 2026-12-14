"""Metric definitions. Every dashboard number is computed by these functions.

Conventions (see ``units.py``): prices are CPM in major currency units, revenue
is in major currency units per event.

* Fill rate              = filled opportunities / eligible opportunities
* No-fill rate           = 1 - fill rate
* Avg winning CPM        = mean price paid per filled impression (CPM)
* Revenue per 1,000 opps = total revenue / eligible opportunities x 1,000  ("RPM")
* Avg bids per auction   = total bids / auctions with a known bid count

Identity used throughout the simulator (when revenue = price paid / 1000):
    RPM = fill rate x avg winning CPM
A metric whose inputs are unavailable is ``None`` -- never zero.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

MEASURE_COLUMNS = ("opportunities", "filled", "revenue", "price_sum", "price_n", "bid_sum", "bid_n")

METRIC_DEFINITIONS: dict[str, str] = {
    "opportunities": "Eligible auction opportunities (ad requests that reached the auction).",
    "fill_rate": "Filled opportunities ÷ eligible opportunities.",
    "no_fill_rate": "1 − fill rate: opportunities that ended without a sold impression.",
    "avg_winning_cpm": "Mean price paid per filled impression, expressed per 1,000 impressions.",
    "rpm": "Revenue per 1,000 opportunities = total revenue ÷ opportunities × 1,000. "
    "Equals fill rate × avg winning CPM when revenue is the price paid.",
    "avg_bids": "Total bids received ÷ auctions with a known bid count.",
    "revenue": "Total revenue earned, in major currency units.",
}


def safe_ratio(numerator: float, denominator: float) -> float | None:
    if denominator is None or numerator is None:
        return None
    if not math.isfinite(denominator) or denominator <= 0 or not math.isfinite(numerator):
        return None
    return float(numerator) / float(denominator)


def fill_rate(filled: float, opportunities: float) -> float | None:
    return safe_ratio(filled, opportunities)


def avg_winning_cpm(price_sum: float, price_n: float) -> float | None:
    return safe_ratio(price_sum, price_n)


def revenue_per_mille(revenue: float, opportunities: float) -> float | None:
    r = safe_ratio(revenue, opportunities)
    return None if r is None else r * 1000.0


@dataclass
class Kpis:
    opportunities: int
    filled: float | None
    fill_rate: float | None
    no_fill_rate: float | None
    avg_winning_cpm: float | None
    revenue: float | None
    rpm: float | None
    avg_bids: float | None

    def to_dict(self) -> dict:
        return asdict(self)


def _nansum(s: pd.Series) -> float | None:
    """Sum that returns None (not 0) when every value is missing."""
    if s.isna().all():
        return None
    return float(s.sum(skipna=True))


def kpis_from_sums(sums: dict[str, float | None]) -> Kpis:
    opps = sums.get("opportunities") or 0.0
    filled = sums.get("filled")
    fr = fill_rate(filled, opps) if filled is not None else None
    revenue = sums.get("revenue")
    price_sum, price_n = sums.get("price_sum"), sums.get("price_n")
    bid_sum, bid_n = sums.get("bid_sum"), sums.get("bid_n")
    return Kpis(
        opportunities=int(round(opps)),
        filled=filled,
        fill_rate=fr,
        no_fill_rate=None if fr is None else 1.0 - fr,
        avg_winning_cpm=avg_winning_cpm(price_sum, price_n) if price_sum is not None else None,
        revenue=revenue,
        rpm=revenue_per_mille(revenue, opps) if revenue is not None else None,
        avg_bids=safe_ratio(bid_sum, bid_n) if bid_sum is not None else None,
    )


def compute_kpis(measures: pd.DataFrame) -> Kpis:
    return kpis_from_sums({c: _nansum(measures[c]) for c in MEASURE_COLUMNS})


def grouped_kpis(measures: pd.DataFrame, by: list[str] | str) -> pd.DataFrame:
    """KPIs per group. Returns one row per group with KPI columns."""
    by = [by] if isinstance(by, str) else list(by)
    g = measures.groupby(by, dropna=False, observed=True)
    sums = g[list(MEASURE_COLUMNS)].sum(min_count=1)
    out = pd.DataFrame(index=sums.index)
    opps = sums["opportunities"].fillna(0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        out["opportunities"] = opps.astype("int64")
        out["fill_rate"] = (sums["filled"] / opps).where(opps > 0)
        out["no_fill_rate"] = 1.0 - out["fill_rate"]
        out["avg_winning_cpm"] = (sums["price_sum"] / sums["price_n"]).where(sums["price_n"] > 0)
        out["revenue"] = sums["revenue"]
        out["rpm"] = (sums["revenue"] / opps * 1000.0).where(opps > 0)
        out["avg_bids"] = (sums["bid_sum"] / sums["bid_n"]).where(sums["bid_n"] > 0)
    return out.reset_index()


def to_jsonable(obj):
    """Recursively convert numpy/pandas scalars to plain, JSON-safe Python values."""
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        return clean_float(obj)
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    if obj is pd.NA or obj is pd.NaT:
        return None
    return obj


def clean_float(x) -> float | None:
    """Convert NaN/inf/numpy scalars to JSON-safe Python values."""
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None
