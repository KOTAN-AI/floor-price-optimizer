"""Write example CSV files for demonstrating the upload workflow.

The rows come from the synthetic generator (a different seed from the demo dataset)
and are renamed to look like a typical ad-server export, so the column-mapping step
has real work to do. They are synthetic, illustrative data -- not customer logs.

    PYTHONPATH=. .venv/bin/python scripts/make_example_csvs.py   (from backend/)
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from app.domain.synthetic import SyntheticConfig, generate

OUT = Path(__file__).resolve().parents[2] / "examples"


def main() -> None:
    OUT.mkdir(exist_ok=True)
    a, _ = generate(SyntheticConfig(n_events=5_000, n_days=14, seed=101, n_publishers=2))
    df = a.rename(columns={
        "event_id": "auction_id", "event_timestamp": "ts", "publisher_id": "site", "placement_id": "ad_unit",
        "inventory_type": "format", "device_type": "device", "country": "geo", "existing_floor_price": "floor_cpm",
        "bid_count": "num_bids", "highest_bid_price": "top_bid_cpm", "second_highest_bid_price": "second_bid_cpm",
        "clearing_price": "price_paid_cpm", "auction_filled": "filled", "revenue": "revenue_usd",
    }).drop(columns=["winning_bid_price", "currency", "experiment_id", "floor_policy_id"])
    df["ts"] = df["ts"].dt.strftime("%Y-%m-%d %H:%M:%S")  # naive timestamps: declare the timezone at import
    df["filled"] = np.where(df["filled"], "yes", "no")
    df.to_csv(OUT / "example_auction_log.csv", index=False)

    bad = df.head(300).copy().astype(object)
    bad.loc[5, "price_paid_cpm"] = "N/A?"
    bad.loc[9, "floor_cpm"] = -0.5
    bad.loc[12, "ts"] = "yesterday"
    bad.to_csv(OUT / "example_auction_log_with_errors.csv", index=False)
    print(f"Wrote {OUT / 'example_auction_log.csv'} ({len(df):,} rows) and the error example.")


if __name__ == "__main__":
    main()
