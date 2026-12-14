"""Reproducible synthetic auction generator.

Shown to users as "Demo data" -- generated for illustration, not customer observations.

Generative story (per auction opportunity):

1. Pick a placement (publisher, format), device, country and timestamp.
2. The impression has a latent value: placement base CPM x device x geo x
   hour-of-day x day-of-week x demand regime x a per-auction shock.
3. The number of bidders is Poisson with a rate that depends on the same factors.
4. Each bidder bids the latent value times its own log-normal noise.
5. The publisher's floor comes from its rules (placement floor x geo tier), plus
   a scheduled manual change and a randomized floor test on a slice of traffic.
6. The outcome is derived from the bids under the declared auction rules:
   filled if the highest bid >= floor; second-price clears at
   max(second-highest bid, floor), first-price at the highest bid.

Bidders here do not react to the floor (they bid their valuation regardless).
That is a simplifying assumption of the generator, stated in the docs.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .schema import AuctionType

SYNTHETIC_LABEL = "Demo data — generated for illustration, not customer observations."


@dataclass(frozen=True)
class PlacementSpec:
    placement_id: str
    publisher_id: str
    inventory_type: str
    base_cpm: float  # median bid CPM for desktop / US / average hour
    mean_bidders: float
    bid_sigma: float  # log-normal dispersion of individual bids
    traffic_weight: float
    floor: float  # publisher's static floor (US / tier-1)


PLACEMENTS: tuple[PlacementSpec, ...] = (
    PlacementSpec("nw-home-leaderboard", "northwind-news", "display", 2.40, 6.0, 0.55, 1.0, 0.50),
    PlacementSpec("nw-article-mrec", "northwind-news", "display", 1.80, 7.5, 0.50, 1.6, 1.00),
    PlacementSpec("nw-article-native", "northwind-news", "native", 1.40, 3.5, 0.60, 0.8, 1.50),
    PlacementSpec("nw-video-preroll", "northwind-news", "video", 9.00, 4.0, 0.65, 0.5, 4.00),
    PlacementSpec("ss-scores-mrec", "summit-sports", "display", 1.60, 8.0, 0.45, 1.4, 0.40),
    PlacementSpec("ss-live-sticky", "summit-sports", "display", 1.20, 5.0, 0.50, 1.2, 0.80),
    PlacementSpec("ss-highlights-outstream", "summit-sports", "video", 6.50, 3.0, 0.70, 0.6, 5.50),
    PlacementSpec("ss-app-interstitial", "summit-sports", "display", 3.20, 2.2, 0.75, 0.5, 0.90),
    PlacementSpec("hr-recipe-mrec", "harbor-recipes", "display", 1.30, 5.5, 0.50, 1.3, 0.60),
    PlacementSpec("hr-recipe-native", "harbor-recipes", "native", 1.10, 2.0, 0.55, 0.9, 0.70),
    PlacementSpec("hr-sidebar-skyscraper", "harbor-recipes", "display", 0.70, 2.5, 0.55, 0.7, 0.25),
    PlacementSpec("hr-video-instream", "harbor-recipes", "video", 7.50, 1.8, 0.75, 0.15, 3.00),
)

PUBLISHER_IDS: tuple[str, ...] = ("northwind-news", "summit-sports", "harbor-recipes")

# device: (value multiplier, bidder-rate multiplier)
DEVICES = {"desktop": (1.00, 1.00), "mobile": (0.72, 0.95), "tablet": (0.85, 0.80), "ctv": (1.60, 0.70)}
DEVICE_MIX = {
    "display": {"desktop": 0.45, "mobile": 0.48, "tablet": 0.07},
    "native": {"desktop": 0.30, "mobile": 0.65, "tablet": 0.05},
    "video": {"desktop": 0.45, "mobile": 0.35, "tablet": 0.05, "ctv": 0.15},
    "app": {"mobile": 0.90, "tablet": 0.10},
}
# country: (traffic share, value multiplier, bidder multiplier, publisher floor tier multiplier)
COUNTRIES = {
    "US": (0.42, 1.00, 1.00, 1.0),
    "GB": (0.10, 0.78, 0.90, 0.8),
    "DE": (0.08, 0.74, 0.85, 0.8),
    "CA": (0.08, 0.80, 0.85, 0.8),
    "BR": (0.12, 0.32, 0.70, 0.4),
    "IN": (0.20, 0.18, 0.65, 0.4),
}
BIDDERS = tuple(f"dsp-{i:02d}" for i in range(1, 13))

FLOOR_TEST_EXPERIMENT = "exp-floor-test-q3"
FLOOR_TEST_ARMS = (("control", 1.00), ("floor-down-25", 0.75), ("floor-up-25", 1.25))
STATIC_POLICY = "static-rules-v1"
# Scheduled manual floor change (exercises time variation in floors).
MANUAL_CHANGE = {"placement_id": "nw-article-mrec", "day": 10, "new_floor": 1.20}


@dataclass(frozen=True)
class SyntheticConfig:
    n_events: int = 120_000
    n_days: int = 28
    start_date: str = "2026-08-03"
    seed: int = 7
    n_publishers: int = 3
    auction_type: AuctionType = AuctionType.SECOND_PRICE
    floor_multiplier: float = 1.0  # scales every existing floor
    bidder_participation: float = 1.0  # scales the expected number of bidders
    bid_dispersion: float = 1.0  # scales bid log-normal dispersion
    demand_regimes: bool = True  # soft-demand week + period-end push
    floor_test_share: float = 0.12  # share of traffic in the randomized floor test
    currency: str = "USD"

    def validate(self) -> None:
        if not 1_000 <= self.n_events <= 1_000_000:
            raise ValueError("n_events must be between 1,000 and 1,000,000")
        if not 7 <= self.n_days <= 120:
            raise ValueError("n_days must be between 7 and 120")
        if not 1 <= self.n_publishers <= len(PUBLISHER_IDS):
            raise ValueError(f"n_publishers must be between 1 and {len(PUBLISHER_IDS)}")
        for name in ("floor_multiplier", "bidder_participation", "bid_dispersion"):
            v = getattr(self, name)
            if not 0.1 <= v <= 5.0:
                raise ValueError(f"{name} must be between 0.1 and 5.0")
        if not 0.0 <= self.floor_test_share <= 0.5:
            raise ValueError("floor_test_share must be between 0 and 0.5")
        if self.auction_type == AuctionType.UNKNOWN:
            raise ValueError("the demo-data generator needs an explicit auction type")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["auction_type"] = AuctionType(self.auction_type).value
        return d


def _regime(day: np.ndarray, n_days: int, enabled: bool) -> tuple[np.ndarray, np.ndarray]:
    """(value multiplier, bidder multiplier) per auction, by day index."""
    value = np.ones(len(day))
    bidders = np.ones(len(day))
    if not enabled:
        return value, bidders
    soft_start = n_days // 2
    soft = (day >= soft_start) & (day < soft_start + 7)
    value[soft], bidders[soft] = 0.82, 0.85
    push = day >= n_days - 4
    value[push], bidders[push] = 1.12, 1.08
    return value, bidders


def generate(config: SyntheticConfig | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return ``(auctions, bids)`` in the canonical schema (prices in CPM)."""
    cfg = config or SyntheticConfig()
    cfg.validate()
    rng = np.random.default_rng(cfg.seed)
    n = cfg.n_events

    pubs = set(PUBLISHER_IDS[: cfg.n_publishers])
    placements = [p for p in PLACEMENTS if p.publisher_id in pubs]
    w = np.array([p.traffic_weight for p in placements])
    p_idx = rng.choice(len(placements), size=n, p=w / w.sum())
    pl = lambda attr: np.array([getattr(p, attr) for p in placements])[p_idx]  # noqa: E731

    # Device by inventory type (the app interstitial is in-app only).
    device = np.empty(n, dtype=object)
    for i, p in enumerate(placements):
        mask = p_idx == i
        mix_key = "app" if "app-" in p.placement_id else p.inventory_type
        mix = DEVICE_MIX[mix_key]
        device[mask] = rng.choice(list(mix), size=mask.sum(), p=np.array(list(mix.values())))
    dev_val = np.array([DEVICES[d][0] for d in device])
    dev_bid = np.array([DEVICES[d][1] for d in device])

    c_names = list(COUNTRIES)
    c_share = np.array([COUNTRIES[c][0] for c in c_names])
    c_idx = rng.choice(len(c_names), size=n, p=c_share / c_share.sum())
    country = np.array(c_names, dtype=object)[c_idx]
    geo_val = np.array([COUNTRIES[c][1] for c in c_names])[c_idx]
    geo_bid = np.array([COUNTRIES[c][2] for c in c_names])[c_idx]
    geo_floor = np.array([COUNTRIES[c][3] for c in c_names])[c_idx]

    # Timestamps: weekends carry less traffic; traffic peaks in the evening (UTC).
    days = np.arange(cfg.n_days)
    start = pd.Timestamp(cfg.start_date, tz="UTC")
    dow_all = (start.dayofweek + days) % 7
    day_w = np.where(dow_all >= 5, 0.85, 1.0)
    day = rng.choice(cfg.n_days, size=n, p=day_w / day_w.sum())
    hours = np.arange(24)
    hour_w = 0.55 + 0.45 * np.clip(np.sin((hours - 5) / 24 * 2 * np.pi), 0, None) + 0.25 * (hours >= 18)
    hour = rng.choice(24, size=n, p=hour_w / hour_w.sum())
    seconds = rng.integers(0, 3600, size=n)
    ts = start + pd.to_timedelta(day, unit="D") + pd.to_timedelta(hour, unit="h") + pd.to_timedelta(seconds, unit="s")
    dow = (start.dayofweek + day) % 7

    hour_val = 1.0 + 0.12 * np.sin((hour - 14) / 24 * 2 * np.pi)
    dow_val = np.where(dow >= 5, 0.93, 1.0)
    dow_bid = np.where(dow >= 5, 0.95, 1.0)
    reg_val, reg_bid = _regime(day, cfg.n_days, cfg.demand_regimes)

    value = (
        pl("base_cpm") * dev_val * geo_val * hour_val * dow_val * reg_val
        * np.exp(rng.normal(0.0, 0.30, size=n))
    )
    lam = pl("mean_bidders") * dev_bid * geo_bid * dow_bid * reg_bid * cfg.bidder_participation
    n_bids = np.minimum(rng.poisson(lam), len(BIDDERS))

    # Individual bids, grouped by auction.
    total = int(n_bids.sum())
    auction_of_bid = np.repeat(np.arange(n), n_bids)
    sigma = (pl("bid_sigma") * cfg.bid_dispersion)[auction_of_bid]
    bid = value[auction_of_bid] * np.exp(rng.normal(0.0, 1.0, size=total) * sigma)
    bid = np.maximum(np.round(bid, 2), 0.01)
    offset = rng.integers(0, len(BIDDERS), size=n)
    rank_in_auction = np.arange(total) - np.repeat(np.cumsum(n_bids) - n_bids, n_bids)
    bidder = np.array(BIDDERS, dtype=object)[(offset[auction_of_bid] + rank_in_auction) % len(BIDDERS)]

    order = np.lexsort((-bid, auction_of_bid))
    sorted_bid = bid[order]
    starts = np.cumsum(n_bids) - n_bids
    highest = np.full(n, np.nan)
    second = np.full(n, np.nan)
    has1, has2 = n_bids >= 1, n_bids >= 2
    highest[has1] = sorted_bid[starts[has1]]
    second[has2] = sorted_bid[starts[has2] + 1]

    # Floors: placement floor x geo tier, scheduled change, randomized floor test.
    base_floor = pl("floor").copy()
    change = (pl("placement_id") == MANUAL_CHANGE["placement_id"]) & (day >= MANUAL_CHANGE["day"])
    base_floor[change] = MANUAL_CHANGE["new_floor"]
    floor = base_floor * geo_floor * cfg.floor_multiplier
    u = rng.random(n)
    in_test = u < cfg.floor_test_share
    arm = np.minimum((u / max(cfg.floor_test_share, 1e-12) * len(FLOOR_TEST_ARMS)).astype(int),
                     len(FLOOR_TEST_ARMS) - 1)
    arm_mult = np.array([m for _, m in FLOOR_TEST_ARMS])[arm]
    floor = np.where(in_test, floor * arm_mult, floor)
    floor = np.round(floor, 2)
    experiment_id = np.where(in_test, FLOOR_TEST_EXPERIMENT, None).astype(object)
    policy_id = np.where(in_test, np.array([a for a, _ in FLOOR_TEST_ARMS], dtype=object)[arm],
                         STATIC_POLICY).astype(object)

    # Outcomes derived from bids under the declared auction rules.
    filled = has1 & (np.nan_to_num(highest, nan=-1.0) >= floor)
    if AuctionType(cfg.auction_type) == AuctionType.SECOND_PRICE:
        price = np.maximum(np.nan_to_num(second, nan=0.0), floor)
    else:
        price = highest
    clearing = np.where(filled, price, np.nan)
    winning = np.where(filled, highest, np.nan)
    revenue = np.where(filled, clearing / 1000.0, 0.0)

    auctions = pd.DataFrame({
        "event_timestamp": ts,
        "publisher_id": pl("publisher_id"),
        "placement_id": pl("placement_id"),
        "inventory_type": pl("inventory_type"),
        "device_type": device,
        "country": country,
        "existing_floor_price": floor,
        "bid_count": n_bids.astype("int64"),
        "highest_bid_price": highest,
        "second_highest_bid_price": second,
        "winning_bid_price": winning,
        "clearing_price": clearing,
        "auction_filled": filled,
        "revenue": revenue,
        "currency": cfg.currency,
        "experiment_id": experiment_id,
        "floor_policy_id": policy_id,
    })
    # Order chronologically and assign stable ids.
    order_t = np.argsort(ts.values, kind="stable")
    auctions = auctions.iloc[order_t].reset_index(drop=True)
    new_pos = np.empty(n, dtype=np.int64)
    new_pos[order_t] = np.arange(n)
    event_ids = np.array([f"syn-{i:07d}" for i in range(n)], dtype=object)
    auctions.insert(0, "event_id", event_ids)

    bids = pd.DataFrame({
        "event_id": event_ids[new_pos[auction_of_bid]],
        "bidder_id": bidder,
        "bid_price": bid,
    })
    for col in ("publisher_id", "placement_id", "inventory_type", "device_type", "country",
                "currency", "experiment_id", "floor_policy_id"):
        auctions[col] = auctions[col].astype("object")
    return auctions, bids
