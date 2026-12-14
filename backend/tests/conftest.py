from __future__ import annotations

import warnings
from pathlib import Path

import pandas as pd
import pytest

warnings.filterwarnings("ignore", category=DeprecationWarning)

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.domain.dataset import Dataset, DatasetMeta  # noqa: E402
from app.domain.schema import (  # noqa: E402
    AuctionType,
    FieldProvenance,
    Granularity,
    PriceBasis,
    Provenance,
    SourceKind,
    fields_for,
)
from app.domain.synthetic import SyntheticConfig, generate  # noqa: E402
from app.main import create_app  # noqa: E402


def make_dataset(table: pd.DataFrame, bids: pd.DataFrame | None = None, *,
                 auction_type: AuctionType = AuctionType.SECOND_PRICE,
                 price_basis: PriceBasis = PriceBasis.CLEARING_PRICE,
                 granularity: Granularity = Granularity.AUCTION,
                 censored: bool | None = False, synthetic: bool = True) -> Dataset:
    prov = [FieldProvenance(f.name, Provenance.OBSERVED if f.name in table.columns else Provenance.ABSENT,
                            f.name if f.name in table.columns else None)
            for f in fields_for(granularity) if f.name not in ("bid_price", "bidder_id")]
    meta = DatasetMeta("ds_test", "demo", "test", SourceKind.SYNTHETIC if synthetic else SourceKind.UPLOADED,
                       granularity, granularity, auction_type, "USD", price_basis, prov, len(table),
                       "2026-01-01T00:00:00+00:00", has_bid_table=bids is not None,
                       below_floor_bids_censored=censored)
    return Dataset(meta, table, bids)


@pytest.fixture(scope="session")
def small_synthetic() -> tuple[pd.DataFrame, pd.DataFrame]:
    return generate(SyntheticConfig(n_events=20_000, n_days=14, seed=11))


@pytest.fixture(scope="session")
def synthetic_ds(small_synthetic) -> Dataset:
    a, b = small_synthetic
    return make_dataset(a, b)


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", demo_mode=True, demo_tenant="demo",
                    api_keys={"key-a": "tenant-a", "key-b": "tenant-b"}, max_upload_bytes=2 * 1024 * 1024)


@pytest.fixture()
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


@pytest.fixture()
def demo_dataset_id(client: TestClient) -> str:
    r = client.post("/api/v1/datasets/synthetic", json={"n_events": 20_000, "n_days": 14, "seed": 3})
    assert r.status_code == 201, r.text
    return r.json()["dataset_id"]
