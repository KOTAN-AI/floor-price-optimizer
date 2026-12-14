import pandas as pd
import pytest

from app.domain.ingestion import (
    ImportOptions,
    IngestionError,
    build_dataset,
    parse_file,
    profile_columns,
    suggest_granularity,
    suggest_mapping,
)
from app.domain.schema import AuctionType, Granularity, PriceBasis
from app.domain.units import PriceUnit

MAX = 5 * 1024 * 1024

VALID_CSV = b"""auction_id,ts,placement,device,geo,floor,bids,top_bid,second_bid,filled,price_paid,revenue
a1,2026-08-01T10:00:00Z,p1,mobile,US,1.00,3,2.50,1.80,true,1.80,0.0018
a2,2026-08-01T11:00:00Z,p1,desktop,US,1.00,1,0.80,,false,,0
a3,2026-08-02T09:00:00Z,p2,mobile,GB,0.50,2,1.20,0.70,true,0.70,0.0007
a4,2026-08-02T12:30:00Z,p2,desktop,GB,0.50,0,,,false,,0
"""


def _opts(mapping, **kw):
    return ImportOptions(mapping=mapping, granularity=kw.pop("granularity", Granularity.AUCTION),
                         auction_type=kw.pop("auction_type", AuctionType.SECOND_PRICE), **kw)


def test_valid_csv_maps_and_builds():
    parsed = parse_file(VALID_CSV, "auctions.csv", MAX)
    mapping = suggest_mapping(list(parsed.frame.columns))
    assert mapping["event_id"] == "auction_id"
    assert mapping["placement_id"] == "placement"
    assert mapping["existing_floor_price"] == "floor"
    assert mapping["highest_bid_price"] == "top_bid"
    assert mapping["clearing_price"] == "price_paid"
    assert suggest_granularity(mapping) == Granularity.AUCTION
    res = build_dataset(parsed.frame, _opts(mapping))
    assert res.ok, [e.message for e in res.errors]
    assert res.valid_rows == 4
    assert res.price_basis == PriceBasis.CLEARING_PRICE
    assert res.table["auction_filled"].tolist() == [True, False, True, False]
    assert str(res.table["event_timestamp"].dt.tz) == "UTC"
    # losing bids below the floor are logged (a2 has top_bid 0.80 < floor 1.00)
    assert res.below_floor_bids_censored is False


def test_profile_detects_types_and_missing():
    parsed = parse_file(VALID_CSV, "auctions.csv", MAX)
    prof = {c["name"]: c for c in profile_columns(parsed.frame)}
    assert prof["ts"]["inferred_type"] == "timestamp"
    assert prof["floor"]["inferred_type"] == "number"
    assert prof["filled"]["inferred_type"] == "boolean"
    assert prof["second_bid"]["missing_count"] == 2


def test_empty_file_rejected():
    with pytest.raises(IngestionError, match="empty"):
        parse_file(b"", "x.csv", MAX)


def test_header_only_file_is_an_error():
    parsed = parse_file(b"auction_id,filled\n", "x.csv", MAX)
    res = build_dataset(parsed.frame, _opts({"event_id": "auction_id", "auction_filled": "filled"}))
    assert not res.ok and res.errors[0].code == "empty_dataset"


def test_wrong_file_type_and_size():
    with pytest.raises(IngestionError, match="Unsupported file type"):
        parse_file(b"a,b\n1,2\n", "data.xlsx", MAX)
    with pytest.raises(IngestionError, match="limit"):
        parse_file(b"a,b\n" + b"1,2\n" * 100, "data.csv", 50)
    with pytest.raises(IngestionError, match="binary"):
        parse_file(b"a,b\x00\n1,2\n", "data.csv", MAX)


def test_malformed_csv_rows():
    with pytest.raises(IngestionError, match="CSV parsing failed"):
        parse_file(b"a,b\n1,2\n3,4,5,6\n", "data.csv", MAX)


def test_missing_required_outcome_field():
    parsed = parse_file(VALID_CSV, "auctions.csv", MAX)
    res = build_dataset(parsed.frame, _opts({"event_id": "auction_id", "placement_id": "placement"}))
    assert not res.ok
    assert res.errors[0].code == "missing_required_field"


def test_unknown_column_and_double_mapping():
    parsed = parse_file(VALID_CSV, "auctions.csv", MAX)
    res = build_dataset(parsed.frame, _opts({"auction_filled": "nope"}))
    assert any(e.code == "unknown_column" for e in res.errors)
    res = build_dataset(parsed.frame, _opts({"clearing_price": "price_paid", "winning_bid_price": "price_paid"}))
    assert any(e.code == "column_mapped_twice" for e in res.errors)


def test_invalid_and_negative_prices():
    csv = b"id,filled,price\n1,1,2.0\n2,1,abc\n3,1,-1.5\n4,0,\n"
    parsed = parse_file(csv, "x.csv", MAX)
    m = {"event_id": "id", "auction_filled": "filled", "clearing_price": "price"}
    res = build_dataset(parsed.frame, _opts(m))
    codes = {e.code for e in res.errors}
    assert {"invalid_numeric", "negative_value"} <= codes
    bad = next(e for e in res.errors if e.code == "invalid_numeric")
    assert bad.count == 1 and "row 3" in bad.examples[0]
    # Opt-in: drop invalid rows instead of failing
    res = build_dataset(parsed.frame, _opts(m, drop_invalid_rows=True))
    assert res.ok and res.dropped_rows == 2 and res.valid_rows == 2


def test_missing_and_invalid_timestamps():
    csv = b"id,ts,filled,price\n1,2026-08-01 10:00,1,2.0\n2,,0,\n3,not-a-date,1,1.0\n"
    parsed = parse_file(csv, "x.csv", MAX)
    m = {"event_id": "id", "event_timestamp": "ts", "auction_filled": "filled", "clearing_price": "price"}
    res = build_dataset(parsed.frame, _opts(m, drop_invalid_rows=True, timezone="America/New_York"))
    assert res.ok
    assert any(w.code == "missing_timestamps" for w in res.warnings)
    assert any(w.code == "invalid_timestamp" for w in res.warnings)
    # naive 10:00 New York (EDT, UTC-4) -> 14:00 UTC
    assert res.table["event_timestamp"].iloc[0] == pd.Timestamp("2026-08-01 14:00", tz="UTC")


def test_incorrect_units_detected():
    # Revenue in micros but declared as currency: revenue/price ratio is ~1e6.
    rows = "\n".join(f"{i},1,2.0,{2000}" for i in range(30))
    parsed = parse_file(f"id,filled,price,rev\n{rows}\n".encode(), "x.csv", MAX)
    m = {"event_id": "id", "auction_filled": "filled", "clearing_price": "price", "revenue": "rev"}
    res = build_dataset(parsed.frame, _opts(m))
    assert any(e.code == "unit_mismatch" for e in res.errors)
    # Per-impression prices declared as CPM: implausible median CPM warning with a suggestion.
    rows = "\n".join(f"{i},1,0.0021" for i in range(30))
    parsed = parse_file(f"id,filled,price\n{rows}\n".encode(), "x.csv", MAX)
    res = build_dataset(parsed.frame, _opts({"event_id": "id", "auction_filled": "filled", "clearing_price": "price"}))
    w = next(w for w in res.warnings if w.code == "implausible_price_unit")
    assert "per_impression" in w.message
    res = build_dataset(parsed.frame, _opts({"event_id": "id", "auction_filled": "filled", "clearing_price": "price"},
                                            price_unit=PriceUnit.PER_IMPRESSION))
    assert not any(w.code == "implausible_price_unit" for w in res.warnings)
    assert res.table["clearing_price"].iloc[0] == pytest.approx(2.1)


def test_mixed_currency_rejected():
    parsed = parse_file(b"id,filled,price,cur\n1,1,2,USD\n2,1,2,EUR\n", "x.csv", MAX)
    res = build_dataset(parsed.frame, _opts({"event_id": "id", "auction_filled": "filled",
                                             "clearing_price": "price", "currency": "cur"}))
    assert any(e.code == "mixed_currency" for e in res.errors)


def test_revenue_never_silently_derived():
    parsed = parse_file(VALID_CSV, "auctions.csv", MAX)
    mapping = {k: v for k, v in suggest_mapping(list(parsed.frame.columns)).items() if k != "revenue"}
    res = build_dataset(parsed.frame, _opts(mapping))
    assert "revenue" not in res.table.columns
    res = build_dataset(parsed.frame, _opts(mapping, derive_revenue_from_price=True))
    assert res.table["revenue"].tolist() == pytest.approx([0.0018, 0.0, 0.0007, 0.0])
    prov = {p.field: p for p in res.provenance}
    assert prov["revenue"].status.value == "derived"


def test_bid_level_rollup():
    csv = b"""auction,bidder,bid,floor,ts,placement
x1,d1,3.0,1.0,2026-08-01T00:00:00Z,p1
x1,d2,2.0,1.0,2026-08-01T00:00:00Z,p1
x1,d3,0.5,1.0,2026-08-01T00:00:00Z,p1
x2,d1,0.8,1.0,2026-08-01T01:00:00Z,p1
"""
    parsed = parse_file(csv, "bids.csv", MAX)
    mapping = suggest_mapping(list(parsed.frame.columns))
    mapping.update({"bid_price": "bid", "bidder_id": "bidder", "event_id": "auction"})
    res = build_dataset(parsed.frame, _opts(mapping, granularity=Granularity.BID))
    assert res.ok, [e.message for e in res.errors]
    t = res.table.set_index("event_id")
    assert t.loc["x1", "bid_count"] == 3 and t.loc["x1", "highest_bid_price"] == 3.0
    assert t.loc["x1", "second_highest_bid_price"] == 2.0
    assert bool(t.loc["x1", "auction_filled"]) and not bool(t.loc["x2", "auction_filled"])
    # second-price clearing = max(second bid, floor)
    assert t.loc["x1", "clearing_price"] == 2.0
    assert len(res.bids) == 4


def test_mapping_ignores_unit_suffixes():
    m = suggest_mapping(["auction_id", "site", "floor_cpm", "top_bid_cpm", "price_paid_cpm", "revenue_usd"])
    assert m == {"event_id": "auction_id", "publisher_id": "site", "existing_floor_price": "floor_cpm",
                 "highest_bid_price": "top_bid_cpm", "clearing_price": "price_paid_cpm", "revenue": "revenue_usd"}
