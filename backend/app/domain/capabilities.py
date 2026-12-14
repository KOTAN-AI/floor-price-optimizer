"""Field-capability system: which analyses a dataset can honestly support.

Each capability is FULL, PARTIAL (supported with a stated limitation) or
UNSUPPORTED (with the reason and the fields that would unlock it).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import pandas as pd

from .dataset import Dataset
from .schema import AuctionType, Granularity, PriceBasis

MIN_FLOOR_VARIATION_DISTINCT = 5


class Level(str, Enum):
    FULL = "full"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"


@dataclass
class Capability:
    key: str
    label: str
    level: Level
    detail: str
    requires: list[str] = field(default_factory=list)

    @property
    def supported(self) -> bool:
        return self.level != Level.UNSUPPORTED

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "level": self.level.value,
            "supported": self.supported,
            "detail": self.detail,
            "requires": self.requires,
        }


class ReplayMode(str, Enum):
    FULL_BIDS = "full_bids"  # every bid per auction is stored
    TOP_TWO_BIDS = "top_two_bids"  # highest + second-highest per auction
    WINNING_BID_FIRST_PRICE = "winning_bid_first_price"  # first-price, winning bid only
    NONE = "none"


def replay_mode(ds: Dataset) -> tuple[ReplayMode, str]:
    """Which offline replay (if any) the dataset supports, and why."""
    m = ds.meta
    if m.stored_granularity == Granularity.AGGREGATE:
        return ReplayMode.NONE, "Aggregated rows contain no per-auction bids, so floors cannot be replayed."
    if m.auction_type == AuctionType.UNKNOWN:
        return ReplayMode.NONE, (
            "The auction type (first- or second-price) was not declared; the price an auction "
            "would clear at under a new floor depends on it."
        )
    if m.has_bid_table:
        return ReplayMode.FULL_BIDS, "All submitted bids are available for each auction."
    if m.has("highest_bid_price"):
        if m.auction_type == AuctionType.FIRST_PRICE:
            return ReplayMode.TOP_TWO_BIDS, (
                "Highest bid per auction is available; in a first-price auction this is sufficient."
            )
        if m.has("second_highest_bid_price"):
            return ReplayMode.TOP_TWO_BIDS, (
                "Highest and second-highest bids are available; for a single-slot second-price "
                "auction these determine the outcome under any floor."
            )
        return ReplayMode.NONE, (
            "Second-price auctions need the second-highest bid to determine the clearing price "
            "under a new floor."
        )
    if m.auction_type == AuctionType.FIRST_PRICE and m.has("winning_bid_price"):
        return ReplayMode.WINNING_BID_FIRST_PRICE, (
            "Only winning bids are known. Raising floors can be replayed; lowering them cannot, "
            "because bids that lost to the floor were not observed."
        )
    return ReplayMode.NONE, (
        "Winning prices alone do not reveal the bid distribution, so the effect of other floors "
        "cannot be replayed."
    )


def floor_variation(ds: Dataset) -> int:
    if not ds.meta.has("existing_floor_price"):
        return 0
    return int(pd.Series(ds.table["existing_floor_price"]).round(2).nunique())


def compute_capabilities(ds: Dataset) -> list[Capability]:
    m = ds.meta
    agg = m.stored_granularity == Granularity.AGGREGATE
    caps: list[Capability] = []

    caps.append(Capability(
        "volume", "Opportunity volume", Level.FULL,
        "Counts eligible auction opportunities." if not agg
        else "Opportunity counts come from the aggregated 'opportunities' column.",
    ))

    if (agg and m.has("impressions")) or (not agg and m.has("auction_filled")):
        derived = not agg and m.field_status("auction_filled").value == "derived"
        caps.append(Capability(
            "fill_rate", "Fill rate", Level.PARTIAL if derived else Level.FULL,
            "Fill outcome was derived from other fields (see field provenance)." if derived
            else "Auction outcomes are recorded.",
        ))
    else:
        caps.append(Capability(
            "fill_rate", "Fill rate", Level.UNSUPPORTED,
            "Auction outcomes are missing, so fill rate cannot be measured.",
            ["auction_filled"] if not agg else ["impressions"],
        ))

    if m.price_basis == PriceBasis.CLEARING_PRICE:
        caps.append(Capability("winning_cpm", "Average winning CPM", Level.FULL,
                               "Computed from the price winners paid (clearing price)."))
    elif m.price_basis == PriceBasis.WINNING_BID:
        first = m.auction_type == AuctionType.FIRST_PRICE
        caps.append(Capability(
            "winning_cpm", "Average winning CPM", Level.FULL if first else Level.PARTIAL,
            "First-price auction: the winning bid is the price paid." if first
            else "Computed from winning bids. In second-price auctions the winner pays less than "
            "its bid, so this overstates the price paid.",
        ))
    elif m.price_basis == PriceBasis.REVENUE_PER_IMPRESSION:
        caps.append(Capability("winning_cpm", "Average winning CPM", Level.PARTIAL,
                               "Revenue-weighted eCPM (revenue ÷ impressions × 1,000) from aggregates."))
    else:
        caps.append(Capability("winning_cpm", "Average winning CPM", Level.UNSUPPORTED,
                               "No price paid or winning bid is available.",
                               ["clearing_price", "winning_bid_price"]))

    if m.revenue_available:
        derived = m.field_status("revenue").value == "derived"
        caps.append(Capability(
            "revenue", "Revenue & revenue per 1,000 opportunities",
            Level.PARTIAL if derived else Level.FULL,
            "Revenue was derived from clearing prices under the declared unit and auction type."
            if derived else "Revenue is recorded.",
        ))
    else:
        caps.append(Capability(
            "revenue", "Revenue & revenue per 1,000 opportunities", Level.UNSUPPORTED,
            "No revenue column, and revenue was not derived from prices (requires an explicit "
            "declaration of price meaning and unit at import).",
            ["revenue", "clearing_price"],
        ))

    if m.has("bid_count") or m.has_bid_table:
        caps.append(Capability("bid_density", "Bid participation", Level.FULL,
                               "Bids per auction are recorded."))
    else:
        caps.append(Capability("bid_density", "Bid participation", Level.UNSUPPORTED,
                               "Bid counts are not available.", ["bid_count"]))

    if m.has_bid_table:
        caps.append(Capability("bid_landscape", "Bid landscape", Level.FULL,
                               "Every submitted bid is available, including losing bids."))
    elif m.has("highest_bid_price"):
        caps.append(Capability("bid_landscape", "Bid landscape", Level.PARTIAL,
                               "Only the top bids per auction are known, not the full distribution."))
    else:
        caps.append(Capability(
            "bid_landscape", "Bid landscape", Level.UNSUPPORTED,
            "Winning prices without losing bids do not describe the full bid distribution.",
            ["bid-level rows (event_id + bid_price)", "highest_bid_price", "second_highest_bid_price"],
        ))

    n_floors = floor_variation(ds)
    if not m.has("existing_floor_price"):
        caps.append(Capability(
            "floor_analysis", "Comparison against existing floors", Level.UNSUPPORTED,
            "No existing floor is recorded, so results cannot be compared with known floor settings.",
            ["existing_floor_price"],
        ))
    elif n_floors < MIN_FLOOR_VARIATION_DISTINCT:
        caps.append(Capability(
            "floor_analysis", "Comparison against existing floors", Level.PARTIAL,
            f"Only {n_floors} distinct floor value(s) observed; floor effects cannot be learned "
            "from historical variation.",
        ))
    else:
        caps.append(Capability("floor_analysis", "Comparison against existing floors", Level.FULL,
                               f"{n_floors} distinct floor values observed."))

    mode, why = replay_mode(ds)
    if mode == ReplayMode.NONE:
        caps.append(Capability("floor_replay", "Offline floor replay", Level.UNSUPPORTED, why,
                               ["bid-level rows or highest/second-highest bids", "declared auction type"]))
    else:
        censored = bool(m.below_floor_bids_censored)
        partial = mode == ReplayMode.WINNING_BID_FIRST_PRICE or censored
        detail = why + (
            " Bids below the existing floor were not logged, so floors lower than the current one "
            "cannot be evaluated." if censored and mode != ReplayMode.WINNING_BID_FIRST_PRICE else ""
        )
        caps.append(Capability("floor_replay", "Offline floor replay",
                               Level.PARTIAL if partial else Level.FULL, detail))

    trainable_reqs = []
    if agg:
        trainable_reqs.append("auction-level rows")
    if not m.has("auction_filled"):
        trainable_reqs.append("auction_filled")
    if not m.has("existing_floor_price"):
        trainable_reqs.append("existing_floor_price")
    if trainable_reqs:
        caps.append(Capability("model_training", "Fill & price model training", Level.UNSUPPORTED,
                               "Required training targets or features are missing.", trainable_reqs))
    elif not m.has("event_timestamp"):
        caps.append(Capability(
            "model_training", "Fill & price model training", Level.PARTIAL,
            "No timestamps: validation must use a random split, which can overstate accuracy.",
        ))
    elif n_floors < MIN_FLOOR_VARIATION_DISTINCT:
        caps.append(Capability(
            "model_training", "Fill & price model training", Level.PARTIAL,
            "Models can be trained, but with little floor variation they cannot learn how "
            "outcomes respond to different floors.",
        ))
    else:
        caps.append(Capability("model_training", "Fill & price model training", Level.FULL,
                               "Outcomes, floors and timestamps support a chronological holdout."))

    if m.has("event_timestamp"):
        caps.append(Capability("time_series", "Performance over time", Level.FULL,
                               "Event timestamps are available."))
    else:
        caps.append(Capability("time_series", "Performance over time", Level.UNSUPPORTED,
                               "No timestamps.", ["event_timestamp"]))

    dims = ds.dimensions
    caps.append(Capability(
        "segmentation", "Inventory segmentation",
        Level.FULL if len(dims) >= 2 else (Level.PARTIAL if dims else Level.UNSUPPORTED),
        f"Dimensions available: {', '.join(dims)}." if dims else "No inventory dimensions mapped.",
        [] if dims else ["placement_id", "device_type", "country"],
    ))

    if m.has("experiment_id") and m.has("floor_policy_id"):
        caps.append(Capability("observed_experiments", "Observed experiment analysis", Level.FULL,
                               "Experiment and policy-arm labels are recorded."))
    else:
        caps.append(Capability("observed_experiments", "Observed experiment analysis", Level.UNSUPPORTED,
                               "No experiment labels in the data. Experiments can still be planned "
                               "and simulated.", ["experiment_id", "floor_policy_id"]))
    return caps


def capability_map(ds: Dataset) -> dict[str, Capability]:
    return {c.key: c for c in compute_capabilities(ds)}
