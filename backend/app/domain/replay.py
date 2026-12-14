"""Offline floor replay.

Given the bids each historical auction received, determine what would have
happened under a different floor -- *holding every bid fixed*. This is the
central assumption and the central limitation: real bidders may change their
bids, participation or shading when floors change, and replay cannot see that.

Rules (single-slot auction, floor f):
* filled  <=> highest bid >= f
* second-price: price = max(second-highest bid, f)   (f alone if one bid)
* first-price:  price = highest bid
* revenue per auction = price / 1000 when filled, else 0
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .capabilities import ReplayMode
from .schema import AuctionType


@dataclass
class ReplayInputs:
    highest: np.ndarray  # NaN where unknown or no bids
    second: np.ndarray  # NaN where < 2 bids or unknown
    no_bids: np.ndarray  # bool: auction known to have received zero bids
    # bool: highest bid unknown but known to be below the observed floor
    # (unfilled auction whose losing bids were not logged).
    censored: np.ndarray
    observed_floor: np.ndarray  # NaN when unknown
    cluster: np.ndarray  # int cluster id (day) for robust standard errors
    auction_type: AuctionType

    def __len__(self) -> int:
        return len(self.highest)


@dataclass
class ReplayResult:
    filled: np.ndarray
    price: np.ndarray  # CPM, NaN when not filled
    revenue: np.ndarray  # currency per auction
    evaluable: np.ndarray  # bool: outcome determinable under this floor

    @property
    def evaluable_share(self) -> float:
        return float(self.evaluable.mean()) if len(self.evaluable) else 0.0


def build_inputs(table: pd.DataFrame, mode: ReplayMode, auction_type: AuctionType) -> ReplayInputs:
    n = len(table)
    get = lambda c: table[c].to_numpy(dtype="float64") if c in table.columns else np.full(n, np.nan)  # noqa: E731
    filled = (
        table["auction_filled"].to_numpy(dtype=bool) if "auction_filled" in table.columns
        else np.zeros(n, dtype=bool)
    )
    bid_count = get("bid_count")
    if mode == ReplayMode.WINNING_BID_FIRST_PRICE:
        highest = np.where(filled, get("winning_bid_price"), np.nan)
        second = np.full(n, np.nan)
    else:
        highest = get("highest_bid_price")
        second = get("second_highest_bid_price")
    no_bids = bid_count == 0
    censored = np.isnan(highest) & ~no_bids & ~filled
    if "event_timestamp" in table.columns:
        ts = pd.to_datetime(table["event_timestamp"], utc=True)
        cluster = pd.factorize(ts.dt.floor("D"))[0]
    else:
        cluster = np.zeros(n, dtype=np.int64)
    return ReplayInputs(
        highest=highest,
        second=second,
        no_bids=no_bids,
        censored=censored,
        observed_floor=get("existing_floor_price"),
        cluster=np.asarray(cluster, dtype=np.int64),
        auction_type=auction_type,
    )


def replay(inputs: ReplayInputs, floor: float | np.ndarray) -> ReplayResult:
    f = np.broadcast_to(np.asarray(floor, dtype="float64"), inputs.highest.shape)
    h = np.nan_to_num(inputs.highest, nan=-np.inf)
    filled = h >= f
    if inputs.auction_type == AuctionType.SECOND_PRICE:
        price = np.maximum(np.nan_to_num(inputs.second, nan=0.0), f)
    else:
        price = inputs.highest
    price = np.where(filled, price, np.nan)
    revenue = np.where(filled, price / 1000.0, 0.0)
    # A censored auction (losing bids unseen, all below its observed floor) is
    # still known to be unfilled under any floor >= that observed floor.
    evaluable = ~inputs.censored | (f >= np.nan_to_num(inputs.observed_floor, nan=np.inf))
    return ReplayResult(filled=filled, price=price, revenue=revenue, evaluable=evaluable)


def cluster_robust_se(x: np.ndarray, cluster: np.ndarray) -> float:
    """Standard error of mean(x), robust to correlation within clusters (days).

    Falls back to the i.i.d. formula when there are fewer than 2 clusters.
    """
    n = len(x)
    if n < 2:
        return float("nan")
    resid = x - x.mean()
    g = np.unique(cluster).size
    if g < 2:
        return float(x.std(ddof=1) / np.sqrt(n))
    sums = np.bincount(cluster, weights=resid)
    return float(np.sqrt(g / (g - 1) * np.sum(sums**2)) / n)
