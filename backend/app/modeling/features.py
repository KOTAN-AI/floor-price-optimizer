"""Feature engineering for fill-probability and price models.

Features are deliberately few and interpretable:
* categorical inventory dimensions present in the dataset
* hour of day and day of week (UTC), when timestamps exist
* log(1 + floor CPM) -- the policy lever the simulator varies
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..domain.schema import DIMENSIONS

MAX_CATEGORIES = 200
OTHER = "__other__"
FLOOR_FEATURE = "log_floor"

FEATURE_DESCRIPTIONS = {
    "publisher_id": "Publisher (categorical).",
    "placement_id": "Placement / ad unit (categorical).",
    "inventory_type": "Inventory format (categorical).",
    "device_type": "Device type (categorical).",
    "country": "Geography (categorical).",
    "hour": "Hour of day, UTC (0–23).",
    "day_of_week": "Day of week, 0 = Monday.",
    FLOOR_FEATURE: "log(1 + floor CPM). The simulator changes only this feature. Fill models are "
                   "constrained to be non-increasing and price models non-decreasing in it.",
}


@dataclass
class FeatureSpec:
    categorical: list[str]
    numeric: list[str]
    categories: dict[str, list[str]] = field(default_factory=dict)

    @property
    def columns(self) -> list[str]:
        return self.categorical + self.numeric

    def to_dict(self) -> dict:
        return {"categorical": self.categorical, "numeric": self.numeric,
                "descriptions": {c: FEATURE_DESCRIPTIONS.get(c, c) for c in self.columns}}


def fit_spec(table: pd.DataFrame) -> FeatureSpec:
    cats = [d for d in DIMENSIONS if d in table.columns and table[d].notna().any()]
    nums = []
    if "event_timestamp" in table.columns and table["event_timestamp"].notna().any():
        nums += ["hour", "day_of_week"]
    nums.append(FLOOR_FEATURE)
    categories = {}
    for c in cats:
        top = table[c].astype(str).value_counts().index[:MAX_CATEGORIES - 1].tolist()
        categories[c] = sorted(top) + [OTHER]
    return FeatureSpec(cats, nums, categories)


def transform(table: pd.DataFrame, spec: FeatureSpec, floor: float | np.ndarray | None = None) -> pd.DataFrame:
    """Build the feature frame. ``floor`` overrides the observed floor (simulation)."""
    X = pd.DataFrame(index=table.index)
    for c in spec.categorical:
        vals = table[c].astype(str)
        known = spec.categories[c]
        vals = vals.where(vals.isin(known), OTHER)
        X[c] = pd.Categorical(vals, categories=known).codes.astype("int64")
    if "hour" in spec.numeric:
        ts = pd.to_datetime(table["event_timestamp"], utc=True)
        X["hour"] = ts.dt.hour.astype("float64")
        X["day_of_week"] = ts.dt.dayofweek.astype("float64")
    f = table["existing_floor_price"].astype("float64") if floor is None else \
        pd.Series(np.broadcast_to(np.asarray(floor, dtype="float64"), len(table)), index=table.index)
    X[FLOOR_FEATURE] = np.log1p(f.clip(lower=0))
    return X[spec.columns]
