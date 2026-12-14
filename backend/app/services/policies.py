"""Floor policies and the low-latency decision path.

Demo scope: "activating" a policy only affects this application's own
``/decisions/floor`` endpoint. No external auction system is contacted.

Decision lookup uses an in-memory, per-tenant table rebuilt whenever a policy
changes state, so serving a decision does no I/O.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from ..domain.schema import DIMENSIONS
from ..storage.store import TenantStore, new_id, now_iso

STATUSES = ("draft", "active", "paused", "rolled_back")

_tables: dict[str, list[dict[str, Any]]] = {}
_lock = threading.Lock()


def _rebuild(store: TenantStore) -> None:
    active = [p for p in store.list_policies() if p["status"] == "active"]
    # Most specific (most matching dimensions) first, then newest.
    active.sort(key=lambda p: (-len(p["segment"]), p["created_at"]), reverse=False)
    with _lock:
        _tables[store.tenant_id] = active


def create_policy(store: TenantStore, body: dict[str, Any]) -> dict[str, Any]:
    segment = {k: [str(x) for x in v] for k, v in (body.get("segment") or {}).items() if v}
    for k in segment:
        if k not in DIMENSIONS:
            raise ValueError(f"Unknown segment dimension '{k}'.")
    store.get_dataset_meta(body["dataset_id"])  # tenant ownership check
    rec = {
        "policy_id": new_id("pol"), "dataset_id": body["dataset_id"], "name": body.get("name") or "Floor policy",
        "segment": segment, "floor": round(float(body["floor"]), 2),
        "baseline_floor": round(float(body["baseline_floor"]), 2), "status": "draft",
        "source": body.get("source") or {}, "created_at": now_iso(), "history": [
            {"at": now_iso(), "status": "draft", "note": "Created from a simulator recommendation."}],
    }
    if rec["floor"] < 0 or rec["baseline_floor"] < 0:
        raise ValueError("Floors cannot be negative.")
    store.save_policy(rec)
    return rec


def set_status(store: TenantStore, policy_id: str, status: str, note: str | None = None) -> dict[str, Any]:
    if status not in STATUSES:
        raise ValueError(f"Status must be one of {', '.join(STATUSES)}.")
    rec = store.get_policy(policy_id)
    rec["status"] = status
    rec.setdefault("history", []).append({"at": now_iso(), "status": status,
                                          "note": note or ("Demo action: affects only this app's decision endpoint.")})
    store.save_policy(rec)
    _rebuild(store)
    return rec


def warm(store: TenantStore) -> None:
    with _lock:
        loaded = store.tenant_id in _tables
    if not loaded:
        _rebuild(store)


def decide(store: TenantStore, context: dict[str, str], default_floor: float, timeout_ms: float) -> dict[str, Any]:
    t0 = time.perf_counter()
    warm(store)
    with _lock:
        table = list(_tables.get(store.tenant_id, []))
    match = None
    for p in table:
        if (time.perf_counter() - t0) * 1000 > timeout_ms:
            return {"floor": default_floor, "source": "fallback_timeout", "policy_id": None,
                    "reason": f"Lookup exceeded the {timeout_ms:g} ms budget; returned the default floor.",
                    "server_latency_ms": (time.perf_counter() - t0) * 1000}
        if all(str(context.get(k)) in v for k, v in p["segment"].items()):
            match = p
            break
    latency = (time.perf_counter() - t0) * 1000
    if match is None:
        return {"floor": default_floor, "source": "fallback_default", "policy_id": None,
                "reason": "No active policy matches this context; returned the caller's default floor.",
                "server_latency_ms": latency}
    return {"floor": match["floor"], "source": "policy", "policy_id": match["policy_id"],
            "reason": f"Matched active policy '{match['name']}'.", "server_latency_ms": latency}
