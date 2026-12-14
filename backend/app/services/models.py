"""Model training orchestration and lookup."""

from __future__ import annotations

from typing import Any

from ..domain.dataset import Dataset
from ..domain.metrics import to_jsonable
from ..modeling.training import TrainingParams, train
from ..storage.store import NotFound, TenantStore, new_id, now_iso


def train_model(store: TenantStore, ds: Dataset, params: TrainingParams) -> dict[str, Any]:
    """Run training and persist the outcome -- including failures and refusals.

    Only a successful run produces a model version and an artifact.
    """
    base = {"dataset_id": ds.meta.dataset_id, "dataset_name": ds.meta.name,
            "data_source": ds.meta.source_kind.value, "created_at": now_iso(), "params": params.__dict__}
    try:
        outcome = train(ds, params)
    except Exception as e:  # training must never take the app down
        record = {**base, "model_id": new_id("mdl"), "version": 0, "status": "failed",
                  "message": f"Training failed: {type(e).__name__}: {e}", "usable_for_simulation": False}
        store.save_model(record, None)
        return record
    if outcome.status in ("insufficient_data", "failed"):
        record = {**base, **outcome.record, "model_id": new_id("mdl"), "version": 0, "status": outcome.status,
                  "message": outcome.message, "usable_for_simulation": False}
        store.save_model(record, None)
        return record
    record = to_jsonable({**base, **outcome.record, "model_id": new_id("mdl"),
                          "version": store.next_model_version(ds.meta.dataset_id), "message": outcome.message})
    store.save_model(record, outcome.artifact)
    return record


def lookup_for_simulation(store: TenantStore, dataset_id: str, model_id: str | None):
    """Return ``(record, bundle)`` for a usable model of *this* dataset, or None."""
    if model_id:
        rec = store.get_model(model_id)
        if rec["dataset_id"] != dataset_id:
            raise ValueError("That model was trained on a different dataset.")
        candidates = [rec]
    else:
        candidates = store.list_models(dataset_id)
    for rec in candidates:
        if rec.get("status") in ("trained", "baseline_only") and rec.get("usable_for_simulation"):
            try:
                return rec, store.load_model_artifact(rec)["bundle"]
            except NotFound:
                continue
    return None
