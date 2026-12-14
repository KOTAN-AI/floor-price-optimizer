"""Train/validation splitting.

Chronological holdout whenever timestamps exist: the model is trained on the
earlier period and validated on the later one, so no future information leaks
into training. Without timestamps a random split is used and flagged.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Split:
    train_idx: np.ndarray
    valid_idx: np.ndarray
    strategy: str  # "chronological" | "random"
    cutoff: str | None
    train_period: tuple[str, str] | None
    valid_period: tuple[str, str] | None
    warning: str | None = None


def chronological_split(table: pd.DataFrame, valid_fraction: float = 0.2, seed: int = 0) -> Split:
    if not 0.05 <= valid_fraction <= 0.5:
        raise ValueError("valid_fraction must be between 0.05 and 0.5")
    if "event_timestamp" in table.columns and table["event_timestamp"].notna().mean() > 0.95:
        t = table[table["event_timestamp"].notna()]
        ts = pd.to_datetime(t["event_timestamp"], utc=True)
        cutoff = ts.quantile(1 - valid_fraction)
        train = t.index[ts < cutoff].to_numpy()
        valid = t.index[ts >= cutoff].to_numpy()
        fmt = lambda x: x.strftime("%Y-%m-%d %H:%M")  # noqa: E731
        return Split(train, valid, "chronological", cutoff.isoformat(),
                     (fmt(ts[ts < cutoff].min()), fmt(ts[ts < cutoff].max())),
                     (fmt(ts[ts >= cutoff].min()), fmt(ts[ts >= cutoff].max())))
    rng = np.random.default_rng(seed)
    idx = table.index.to_numpy().copy()
    rng.shuffle(idx)
    k = int(len(idx) * valid_fraction)
    return Split(np.sort(idx[k:]), np.sort(idx[:k]), "random", None, None, None,
                 "No usable timestamps: a random split was used. Validation scores may be optimistic "
                 "because training and validation periods overlap.")
