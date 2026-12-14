"""Canonical auction-event schema.

Different sources carry different subsets of these fields. No field is filled
in unless it was mapped from the source or derived by an explicitly documented
rule (recorded in :class:`FieldProvenance`).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Granularity(str, Enum):
    """What one row of the source represents."""

    BID = "bid"  # one row per bid; several rows share an event_id
    AUCTION = "auction"  # one row per auction opportunity
    AGGREGATE = "aggregate"  # one row per (period, segment) with counts and totals


class AuctionType(str, Enum):
    FIRST_PRICE = "first_price"
    SECOND_PRICE = "second_price"
    UNKNOWN = "unknown"


class FieldType(str, Enum):
    STRING = "string"
    FLOAT = "float"
    INT = "int"
    BOOL = "bool"
    TIMESTAMP = "timestamp"


class SourceKind(str, Enum):
    SYNTHETIC = "synthetic"
    UPLOADED = "uploaded"


@dataclass(frozen=True)
class FieldSpec:
    name: str
    type: FieldType
    description: str
    granularities: tuple[Granularity, ...]
    is_price: bool = False  # converted to CPM at import
    is_money: bool = False  # converted to major currency units at import
    aliases: tuple[str, ...] = ()


_A = (Granularity.AUCTION,)
_AB = (Granularity.AUCTION, Granularity.BID)
_ALL = (Granularity.AUCTION, Granularity.BID, Granularity.AGGREGATE)

CANONICAL_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("event_id", FieldType.STRING, "Unique auction opportunity identifier.", _AB,
              aliases=("auction_id", "bid_id", "bidid", "request_id", "impression_id", "imp_id")),
    FieldSpec("event_timestamp", FieldType.TIMESTAMP,
              "When the auction ran (aggregate rows: start of the reporting period).", _ALL,
              aliases=("timestamp", "ts", "time", "event_time", "date", "datetime", "day")),
    FieldSpec("publisher_id", FieldType.STRING, "Publisher or seller account.", _ALL,
              aliases=("publisher", "pub_id", "seller_id", "site", "site_id", "domain", "app_id")),
    FieldSpec("placement_id", FieldType.STRING, "Ad unit / slot / placement.", _ALL,
              aliases=("placement", "ad_unit", "adunit", "ad_unit_id", "adslotid", "slot_id", "tag_id")),
    FieldSpec("inventory_type", FieldType.STRING, "Format: display, video, native, ...", _ALL,
              aliases=("format", "ad_format", "media_type", "adslotformat")),
    FieldSpec("device_type", FieldType.STRING, "desktop, mobile, tablet, ctv, ...", _ALL,
              aliases=("device", "devicetype", "platform")),
    FieldSpec("country", FieldType.STRING, "Country or geography of the impression.", _ALL,
              aliases=("geo", "country_code", "region", "market")),
    FieldSpec("existing_floor_price", FieldType.FLOAT, "Floor (reserve) price in force for the auction.",
              _ALL, is_price=True,
              aliases=("floor", "floor_price", "reserve_price", "bidfloor", "adslotfloorprice")),
    FieldSpec("bid_count", FieldType.INT, "Number of bids received for the auction.", _A,
              aliases=("bids", "num_bids", "n_bids", "bid_responses")),
    FieldSpec("highest_bid_price", FieldType.FLOAT,
              "Highest bid received, including bids below the floor if logged.", _A, is_price=True,
              aliases=("highest_bid", "max_bid", "top_bid")),
    FieldSpec("second_highest_bid_price", FieldType.FLOAT, "Second-highest bid received.", _A,
              is_price=True, aliases=("second_highest_bid", "second_bid", "runner_up_bid")),
    FieldSpec("winning_bid_price", FieldType.FLOAT, "Bid submitted by the winner (filled auctions).",
              _A, is_price=True, aliases=("winning_bid", "win_bid", "winning_price")),
    FieldSpec("clearing_price", FieldType.FLOAT, "Price the winner actually paid (filled auctions).",
              _A, is_price=True,
              aliases=("clear_price", "paying_price", "payingprice", "price_paid", "cpm")),
    FieldSpec("auction_filled", FieldType.BOOL, "Whether an ad was sold for the opportunity.", _A,
              aliases=("filled", "is_filled", "won", "sold", "impression")),
    FieldSpec("revenue", FieldType.FLOAT, "Amount earned for the event.", _ALL, is_money=True,
              aliases=("earnings", "income", "gross_revenue", "net_revenue")),
    FieldSpec("currency", FieldType.STRING, "ISO currency code of prices and revenue.", _ALL,
              aliases=("currency_code", "cur")),
    FieldSpec("experiment_id", FieldType.STRING, "Experiment the auction belonged to, if any.", _AB,
              aliases=("experiment", "test_id")),
    FieldSpec("floor_policy_id", FieldType.STRING, "Floor policy / experiment arm applied.", _AB,
              aliases=("policy_id", "arm", "variant", "treatment")),
    # Bid-level only
    FieldSpec("bid_price", FieldType.FLOAT, "Price of an individual bid.", (Granularity.BID,),
              is_price=True, aliases=("bid", "bid_amount", "biddingprice", "price")),
    FieldSpec("bidder_id", FieldType.STRING, "Bidder / DSP that submitted the bid.", (Granularity.BID,),
              aliases=("bidder", "dsp", "dsp_id", "buyer_id")),
    # Aggregate only
    FieldSpec("opportunities", FieldType.INT, "Eligible auction opportunities in the period.",
              (Granularity.AGGREGATE,), aliases=("ad_requests", "requests", "auctions")),
    FieldSpec("impressions", FieldType.INT, "Filled opportunities (impressions sold) in the period.",
              (Granularity.AGGREGATE,), aliases=("imps", "filled_impressions", "paid_impressions")),
)

FIELDS_BY_NAME: dict[str, FieldSpec] = {f.name: f for f in CANONICAL_FIELDS}

# Dimensions that can be used to segment inventory, in display order.
DIMENSIONS: tuple[str, ...] = (
    "publisher_id",
    "placement_id",
    "inventory_type",
    "device_type",
    "country",
)

DIMENSION_LABELS: dict[str, str] = {
    "publisher_id": "Publisher",
    "placement_id": "Placement",
    "inventory_type": "Inventory type",
    "device_type": "Device",
    "country": "Geography",
}

# Columns of the stored auction-level canonical table.
AUCTION_COLUMNS: tuple[str, ...] = tuple(
    f.name for f in CANONICAL_FIELDS if Granularity.AUCTION in f.granularities
)
AGGREGATE_COLUMNS: tuple[str, ...] = tuple(
    f.name for f in CANONICAL_FIELDS if Granularity.AGGREGATE in f.granularities
)


def fields_for(granularity: Granularity) -> list[FieldSpec]:
    return [f for f in CANONICAL_FIELDS if granularity in f.granularities]


class Provenance(str, Enum):
    OBSERVED = "observed"  # mapped directly from a source column
    DERIVED = "derived"  # computed from observed fields by a documented rule
    ABSENT = "absent"  # not available


@dataclass(frozen=True)
class FieldProvenance:
    field: str
    status: Provenance
    source_column: str | None = None
    rule: str | None = None

    def to_dict(self) -> dict:
        return {
            "field": self.field,
            "status": self.status.value,
            "source_column": self.source_column,
            "rule": self.rule,
        }


class PriceBasis(str, Enum):
    """What the 'average winning CPM' metric is computed from for a dataset."""

    CLEARING_PRICE = "clearing_price"  # price the winner paid
    WINNING_BID = "winning_bid"  # equals price paid only in first-price auctions
    REVENUE_PER_IMPRESSION = "revenue_per_impression"  # aggregates: revenue / impressions
    NONE = "none"
