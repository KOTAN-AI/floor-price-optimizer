"""Unit conventions.

Internal convention (applies to every stored, canonical dataset):

* All price fields (floors, bids, winning and clearing prices) are **CPM in major
  currency units** — e.g. ``2.50`` means USD 2.50 per 1,000 impressions.
* ``revenue`` is the **amount actually earned for that event, in major currency
  units** — e.g. one impression cleared at a 2.50 CPM earns ``0.0025``.

Source data is converted to this convention exactly once, at import time.
"""

from __future__ import annotations

from enum import Enum

import numpy as np
import pandas as pd

IMPRESSIONS_PER_MILLE = 1000.0


class PriceUnit(str, Enum):
    CPM = "cpm"  # currency per 1,000 impressions (major units)
    PER_IMPRESSION = "per_impression"  # currency per single impression
    CPM_MICROS = "cpm_micros"  # CPM x 1,000,000 (common in ad-server logs)
    CPM_MINOR = "cpm_minor"  # CPM in minor units (cents, fen): CPM x 100


class RevenueUnit(str, Enum):
    CURRENCY = "currency"  # major units (dollars)
    MINOR = "minor"  # cents / fen
    MICROS = "micros"  # currency x 1,000,000


_PRICE_FACTORS = {
    PriceUnit.CPM: 1.0,
    PriceUnit.PER_IMPRESSION: IMPRESSIONS_PER_MILLE,
    PriceUnit.CPM_MICROS: 1e-6,
    PriceUnit.CPM_MINOR: 0.01,
}

_REVENUE_FACTORS = {
    RevenueUnit.CURRENCY: 1.0,
    RevenueUnit.MINOR: 0.01,
    RevenueUnit.MICROS: 1e-6,
}

# Plausible range of a *median* CPM (major units) for programmatic display/video.
# Used only to warn about likely unit mistakes, never to change data.
PLAUSIBLE_MEDIAN_CPM = (0.02, 200.0)


def price_to_cpm(values: pd.Series, unit: PriceUnit) -> pd.Series:
    return values.astype("float64") * _PRICE_FACTORS[PriceUnit(unit)]


def revenue_to_currency(values: pd.Series, unit: RevenueUnit) -> pd.Series:
    return values.astype("float64") * _REVENUE_FACTORS[RevenueUnit(unit)]


def cpm_to_revenue_per_impression(cpm: np.ndarray | pd.Series) -> np.ndarray | pd.Series:
    """Revenue earned by one impression sold at ``cpm``."""
    return cpm / IMPRESSIONS_PER_MILLE


def suggest_price_unit(median_value: float) -> PriceUnit | None:
    """Guess which unit would put ``median_value`` in a plausible CPM range.

    Returns ``None`` when the declared unit already looks plausible or when no
    single unit is clearly better. Callers turn this into a warning only.
    """
    if not np.isfinite(median_value) or median_value <= 0:
        return None
    lo, hi = PLAUSIBLE_MEDIAN_CPM
    plausible = [u for u, f in _PRICE_FACTORS.items() if lo <= median_value * f <= hi]
    return plausible[0] if len(plausible) == 1 else None
