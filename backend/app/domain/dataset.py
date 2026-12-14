"""In-memory representation of an imported, canonical dataset."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from .schema import (
    DIMENSIONS,
    AuctionType,
    FieldProvenance,
    Granularity,
    PriceBasis,
    Provenance,
    SourceKind,
)


@dataclass
class DatasetMeta:
    dataset_id: str
    tenant_id: str
    name: str
    source_kind: SourceKind
    source_granularity: Granularity  # what the uploaded rows represented
    # Stored granularity: AUCTION (bid-level uploads are rolled up to auctions and
    # the bids kept alongside) or AGGREGATE.
    stored_granularity: Granularity
    auction_type: AuctionType
    currency: str
    price_basis: PriceBasis
    provenance: list[FieldProvenance]
    row_count: int
    created_at: str
    has_bid_table: bool = False
    source_filename: str | None = None
    time_start: str | None = None
    time_end: str | None = None
    timezone_note: str = "Timestamps are stored in UTC."
    # True when unfilled auctions carry no highest-bid information (bids below the
    # floor were not logged), which censors replay of lower floors.
    below_floor_bids_censored: bool | None = None
    import_warnings: list[str] = field(default_factory=list)
    generator: dict[str, Any] | None = None  # synthetic generator config, if synthetic

    def field_status(self, name: str) -> Provenance:
        for p in self.provenance:
            if p.field == name:
                return p.status
        return Provenance.ABSENT

    def has(self, name: str) -> bool:
        return self.field_status(name) != Provenance.ABSENT

    @property
    def revenue_available(self) -> bool:
        return self.has("revenue")

    @property
    def is_synthetic(self) -> bool:
        return self.source_kind == SourceKind.SYNTHETIC

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "tenant_id": self.tenant_id,
            "name": self.name,
            "source_kind": self.source_kind.value,
            "source_granularity": self.source_granularity.value,
            "stored_granularity": self.stored_granularity.value,
            "auction_type": self.auction_type.value,
            "currency": self.currency,
            "price_basis": self.price_basis.value,
            "provenance": [p.to_dict() for p in self.provenance],
            "row_count": self.row_count,
            "created_at": self.created_at,
            "has_bid_table": self.has_bid_table,
            "source_filename": self.source_filename,
            "time_start": self.time_start,
            "time_end": self.time_end,
            "timezone_note": self.timezone_note,
            "below_floor_bids_censored": self.below_floor_bids_censored,
            "import_warnings": list(self.import_warnings),
            "generator": self.generator,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "DatasetMeta":
        return cls(
            dataset_id=d["dataset_id"],
            tenant_id=d["tenant_id"],
            name=d["name"],
            source_kind=SourceKind(d["source_kind"]),
            source_granularity=Granularity(d["source_granularity"]),
            stored_granularity=Granularity(d["stored_granularity"]),
            auction_type=AuctionType(d["auction_type"]),
            currency=d["currency"],
            price_basis=PriceBasis(d["price_basis"]),
            provenance=[
                FieldProvenance(p["field"], Provenance(p["status"]), p.get("source_column"), p.get("rule"))
                for p in d["provenance"]
            ],
            row_count=d["row_count"],
            created_at=d["created_at"],
            has_bid_table=d.get("has_bid_table", False),
            source_filename=d.get("source_filename"),
            time_start=d.get("time_start"),
            time_end=d.get("time_end"),
            timezone_note=d.get("timezone_note", "Timestamps are stored in UTC."),
            below_floor_bids_censored=d.get("below_floor_bids_censored"),
            import_warnings=list(d.get("import_warnings", [])),
            generator=d.get("generator"),
        )


@dataclass
class Dataset:
    meta: DatasetMeta
    table: pd.DataFrame  # auction-level or aggregate canonical table
    bids: pd.DataFrame | None = None  # event_id, bid_price[, bidder_id]

    @property
    def dimensions(self) -> list[str]:
        return [d for d in DIMENSIONS if d in self.table.columns and self.meta.has(d)]

    def measure_frame(self) -> pd.DataFrame:
        """Additive measures per row, so any grouping can be summed then divided.

        Columns: dims, event_timestamp (if any), existing_floor_price (if any),
        opportunities, filled, revenue, price_sum, price_n, bid_sum, bid_n.
        Unavailable measures are NaN, never zero.
        """
        t = self.table
        out = pd.DataFrame(index=t.index)
        for col in self.dimensions:
            out[col] = t[col]
        if self.meta.has("event_timestamp"):
            out["event_timestamp"] = t["event_timestamp"]
        if self.meta.has("existing_floor_price"):
            out["existing_floor_price"] = t["existing_floor_price"]
        for col in ("experiment_id", "floor_policy_id"):
            if self.meta.has(col):
                out[col] = t[col]

        nan = np.full(len(t), np.nan)
        if self.meta.stored_granularity == Granularity.AGGREGATE:
            out["opportunities"] = t["opportunities"].astype("float64")
            out["filled"] = t["impressions"].astype("float64") if self.meta.has("impressions") else nan
            out["revenue"] = t["revenue"].astype("float64") if self.meta.revenue_available else nan
            if self.meta.price_basis == PriceBasis.REVENUE_PER_IMPRESSION:
                # eCPM over the period = revenue / impressions * 1000
                out["price_sum"] = out["revenue"] * 1000.0
                out["price_n"] = out["filled"]
            else:
                out["price_sum"] = nan
                out["price_n"] = nan
            out["bid_sum"] = nan
            out["bid_n"] = nan
            return out

        out["opportunities"] = 1.0
        out["filled"] = (
            t["auction_filled"].astype("float64") if self.meta.has("auction_filled") else nan
        )
        out["revenue"] = t["revenue"].astype("float64") if self.meta.revenue_available else nan
        price_col = {
            PriceBasis.CLEARING_PRICE: "clearing_price",
            PriceBasis.WINNING_BID: "winning_bid_price",
        }.get(self.meta.price_basis)
        if price_col is not None:
            price = t[price_col].astype("float64")
            if self.meta.has("auction_filled"):
                price = price.where(t["auction_filled"].astype(bool))
            out["price_sum"] = price.fillna(0.0)
            out["price_n"] = price.notna().astype("float64")
        else:
            out["price_sum"] = nan
            out["price_n"] = nan
        if self.meta.has("bid_count"):
            bc = t["bid_count"].astype("float64")
            out["bid_sum"] = bc.fillna(0.0)
            out["bid_n"] = bc.notna().astype("float64")
        else:
            out["bid_sum"] = nan
            out["bid_n"] = nan
        return out
