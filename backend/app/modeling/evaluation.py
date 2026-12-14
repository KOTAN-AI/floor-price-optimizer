"""Model evaluation metrics, computed only on the validation period."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, log_loss, mean_absolute_error, roc_auc_score

from ..domain.metrics import clean_float


def classification_metrics(y: np.ndarray, p: np.ndarray, reference_rate: float) -> dict:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    ref = np.full_like(p, np.clip(reference_rate, 1e-6, 1 - 1e-6))
    out = {
        "n": int(len(y)),
        "positive_rate": clean_float(y.mean()),
        "log_loss": clean_float(log_loss(y, p, labels=[0, 1])),
        "brier": clean_float(brier_score_loss(y, p)),
        "reference_log_loss": clean_float(log_loss(y, ref, labels=[0, 1])),
        "reference_brier": clean_float(brier_score_loss(y, ref)),
        "auc": None,
    }
    if 0 < y.sum() < len(y):
        out["auc"] = clean_float(roc_auc_score(y, p))
    return out


def calibration_table(y: np.ndarray, p: np.ndarray, bins: int = 10) -> list[dict]:
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    rows = []
    for b in range(bins):
        mask = idx == b
        if mask.sum() == 0:
            continue
        rows.append({"bin": f"{edges[b]:.1f}–{edges[b + 1]:.1f}", "n": int(mask.sum()),
                     "mean_predicted": clean_float(p[mask].mean()), "observed_rate": clean_float(y[mask].mean())})
    return rows


def expected_calibration_error(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float | None:
    rows = calibration_table(y, p, bins)
    n = sum(r["n"] for r in rows)
    if n == 0:
        return None
    return clean_float(sum(r["n"] * abs(r["mean_predicted"] - r["observed_rate"]) for r in rows) / n)


def regression_metrics(y: np.ndarray, pred: np.ndarray, reference: np.ndarray) -> dict:
    return {
        "n": int(len(y)),
        "mae": clean_float(mean_absolute_error(y, pred)),
        "median_ae": clean_float(np.median(np.abs(y - pred))),
        "reference_mae": clean_float(mean_absolute_error(y, reference)),
        "mean_actual": clean_float(y.mean()),
        "mean_predicted": clean_float(pred.mean()),
    }


def segment_table(frame: pd.DataFrame, by: str) -> list[dict]:
    """frame columns: by, filled, p_fill, revenue, pred_revenue."""
    rows = []
    for key, g in frame.groupby(by, observed=True):
        y = g["filled"].to_numpy(dtype=float)
        p = np.clip(g["p_fill"].to_numpy(), 1e-6, 1 - 1e-6)
        rows.append({
            "segment": str(key), "n": int(len(g)),
            "observed_fill": clean_float(y.mean()), "predicted_fill": clean_float(p.mean()),
            "log_loss": clean_float(log_loss(y, p, labels=[0, 1])) if len(g) else None,
            "observed_rpm": clean_float(g["revenue"].mean() * 1000) if g["revenue"].notna().any() else None,
            "predicted_rpm": clean_float(g["pred_revenue"].mean() * 1000) if g["pred_revenue"].notna().any() else None,
        })
    rows.sort(key=lambda r: -r["n"])
    return rows
