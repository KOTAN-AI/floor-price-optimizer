"""Persistence: SQLite for metadata, Parquet for tables, joblib for model artifacts.

Every read and write is scoped to one tenant. A record belonging to another
tenant is indistinguishable from a missing record (``NotFound``), so ids cannot
be used to probe other tenants' data.

The interface is deliberately small so it can be re-implemented on PostgreSQL
and object storage without touching services.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import threading
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import joblib
import pandas as pd

from ..domain.dataset import Dataset, DatasetMeta

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    dataset_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, meta_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS uploads (
    upload_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, filename TEXT NOT NULL,
    detected_format TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS models (
    model_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, dataset_id TEXT NOT NULL, version INTEGER NOT NULL,
    record_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS experiments (
    experiment_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, dataset_id TEXT NOT NULL,
    record_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS policies (
    policy_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, dataset_id TEXT NOT NULL,
    record_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_datasets_tenant ON datasets(tenant_id);
CREATE INDEX IF NOT EXISTS ix_models_tenant ON models(tenant_id, dataset_id);
CREATE INDEX IF NOT EXISTS ix_experiments_tenant ON experiments(tenant_id);
CREATE INDEX IF NOT EXISTS ix_policies_tenant ON policies(tenant_id);
"""

_CACHE_SIZE = 6


class NotFound(LookupError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def check_id(value: str, what: str = "id") -> str:
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise NotFound(f"Invalid {what}.")
    return value


class Storage:
    """Process-wide storage root. Use :meth:`for_tenant` for all data access."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "metadata.sqlite3"
        self._lock = threading.Lock()
        self._cache: OrderedDict[tuple[str, str], Dataset] = OrderedDict()
        with self.connect() as con:
            con.executescript(_SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.db_path, timeout=10)
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def for_tenant(self, tenant_id: str) -> "TenantStore":
        return TenantStore(self, check_id(tenant_id, "tenant id"))

    # cache helpers
    def _cache_get(self, key: tuple[str, str]) -> Dataset | None:
        with self._lock:
            ds = self._cache.get(key)
            if ds is not None:
                self._cache.move_to_end(key)
            return ds

    def _cache_put(self, key: tuple[str, str], ds: Dataset) -> None:
        with self._lock:
            self._cache[key] = ds
            self._cache.move_to_end(key)
            while len(self._cache) > _CACHE_SIZE:
                self._cache.popitem(last=False)

    def _cache_drop(self, key: tuple[str, str]) -> None:
        with self._lock:
            self._cache.pop(key, None)


class TenantStore:
    def __init__(self, storage: Storage, tenant_id: str):
        self.storage = storage
        self.tenant_id = tenant_id
        self.root = storage.data_dir / "tenants" / tenant_id

    # ------------------------------------------------------------------ datasets
    def _dataset_dir(self, dataset_id: str) -> Path:
        return self.root / "datasets" / check_id(dataset_id, "dataset id")

    def save_dataset(self, meta: DatasetMeta, table: pd.DataFrame, bids: pd.DataFrame | None) -> None:
        if meta.tenant_id != self.tenant_id:
            raise PermissionError("Dataset tenant does not match the store tenant.")
        d = self._dataset_dir(meta.dataset_id)
        d.mkdir(parents=True, exist_ok=True)
        table.to_parquet(d / "table.parquet", index=False)
        if bids is not None:
            bids.to_parquet(d / "bids.parquet", index=False)
        with self.storage.connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO datasets (dataset_id, tenant_id, meta_json, created_at) VALUES (?,?,?,?)",
                (meta.dataset_id, self.tenant_id, json.dumps(meta.to_dict()), meta.created_at),
            )

    def list_datasets(self) -> list[DatasetMeta]:
        with self.storage.connect() as con:
            rows = con.execute(
                "SELECT meta_json FROM datasets WHERE tenant_id=? ORDER BY created_at DESC", (self.tenant_id,)
            ).fetchall()
        return [DatasetMeta.from_dict(json.loads(r[0])) for r in rows]

    def get_dataset_meta(self, dataset_id: str) -> DatasetMeta:
        check_id(dataset_id, "dataset id")
        with self.storage.connect() as con:
            row = con.execute(
                "SELECT meta_json FROM datasets WHERE tenant_id=? AND dataset_id=?", (self.tenant_id, dataset_id)
            ).fetchone()
        if row is None:
            raise NotFound(f"Dataset '{dataset_id}' not found.")
        return DatasetMeta.from_dict(json.loads(row[0]))

    def load_dataset(self, dataset_id: str) -> Dataset:
        key = (self.tenant_id, dataset_id)
        cached = self.storage._cache_get(key)
        if cached is not None:
            return cached
        meta = self.get_dataset_meta(dataset_id)
        d = self._dataset_dir(dataset_id)
        table = pd.read_parquet(d / "table.parquet")
        if "event_timestamp" in table.columns:
            table["event_timestamp"] = pd.to_datetime(table["event_timestamp"], utc=True)
        bids = pd.read_parquet(d / "bids.parquet") if (d / "bids.parquet").exists() else None
        ds = Dataset(meta=meta, table=table, bids=bids)
        self.storage._cache_put(key, ds)
        return ds

    def delete_dataset(self, dataset_id: str) -> None:
        self.get_dataset_meta(dataset_id)  # ownership check
        with self.storage.connect() as con:
            con.execute("DELETE FROM datasets WHERE tenant_id=? AND dataset_id=?", (self.tenant_id, dataset_id))
            con.execute("DELETE FROM models WHERE tenant_id=? AND dataset_id=?", (self.tenant_id, dataset_id))
            con.execute("DELETE FROM experiments WHERE tenant_id=? AND dataset_id=?", (self.tenant_id, dataset_id))
            con.execute("DELETE FROM policies WHERE tenant_id=? AND dataset_id=?", (self.tenant_id, dataset_id))
        shutil.rmtree(self._dataset_dir(dataset_id), ignore_errors=True)
        shutil.rmtree(self.root / "models" / dataset_id, ignore_errors=True)
        self.storage._cache_drop((self.tenant_id, dataset_id))

    # ------------------------------------------------------------------ uploads
    def save_upload(self, content: bytes, filename: str, detected_format: str) -> str:
        upload_id = new_id("up")
        d = self.root / "uploads"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{upload_id}.bin").write_bytes(content)
        with self.storage.connect() as con:
            con.execute(
                "INSERT INTO uploads (upload_id, tenant_id, filename, detected_format, created_at) VALUES (?,?,?,?,?)",
                (upload_id, self.tenant_id, filename, detected_format, now_iso()),
            )
        return upload_id

    def get_upload(self, upload_id: str) -> tuple[bytes, str, str]:
        check_id(upload_id, "upload id")
        with self.storage.connect() as con:
            row = con.execute(
                "SELECT filename, detected_format FROM uploads WHERE tenant_id=? AND upload_id=?",
                (self.tenant_id, upload_id),
            ).fetchone()
        path = self.root / "uploads" / f"{upload_id}.bin"
        if row is None or not path.exists():
            raise NotFound(f"Upload '{upload_id}' not found. Upload the file again.")
        return path.read_bytes(), row[0], row[1]

    def delete_upload(self, upload_id: str) -> None:
        check_id(upload_id, "upload id")
        (self.root / "uploads" / f"{upload_id}.bin").unlink(missing_ok=True)
        with self.storage.connect() as con:
            con.execute("DELETE FROM uploads WHERE tenant_id=? AND upload_id=?", (self.tenant_id, upload_id))

    # ------------------------------------------------------------------ models
    def next_model_version(self, dataset_id: str) -> int:
        with self.storage.connect() as con:
            row = con.execute(
                "SELECT COALESCE(MAX(version), 0) FROM models WHERE tenant_id=? AND dataset_id=?",
                (self.tenant_id, dataset_id),
            ).fetchone()
        return int(row[0]) + 1

    def save_model(self, record: dict[str, Any], artifact: Any | None) -> None:
        if artifact is not None:
            d = self.root / "models" / check_id(record["dataset_id"])
            d.mkdir(parents=True, exist_ok=True)
            joblib.dump(artifact, d / f"{check_id(record['model_id'])}.joblib")
        with self.storage.connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO models (model_id, tenant_id, dataset_id, version, record_json, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (record["model_id"], self.tenant_id, record["dataset_id"], record["version"],
                 json.dumps(record), record["created_at"]),
            )

    def list_models(self, dataset_id: str | None = None) -> list[dict[str, Any]]:
        q = "SELECT record_json FROM models WHERE tenant_id=?"
        args: list[Any] = [self.tenant_id]
        if dataset_id:
            q += " AND dataset_id=?"
            args.append(dataset_id)
        with self.storage.connect() as con:
            rows = con.execute(q + " ORDER BY created_at DESC, version DESC", args).fetchall()
        return [json.loads(r[0]) for r in rows]

    def get_model(self, model_id: str) -> dict[str, Any]:
        check_id(model_id, "model id")
        with self.storage.connect() as con:
            row = con.execute(
                "SELECT record_json FROM models WHERE tenant_id=? AND model_id=?", (self.tenant_id, model_id)
            ).fetchone()
        if row is None:
            raise NotFound(f"Model '{model_id}' not found.")
        return json.loads(row[0])

    def load_model_artifact(self, record: dict[str, Any]) -> Any:
        path = self.root / "models" / check_id(record["dataset_id"]) / f"{check_id(record['model_id'])}.joblib"
        if not path.exists():
            raise NotFound("Model artifact is missing.")
        return joblib.load(path)

    # ------------------------------------------------------------------ generic records
    def _save_record(self, table: str, key: str, record: dict[str, Any]) -> None:
        with self.storage.connect() as con:
            con.execute(
                f"INSERT OR REPLACE INTO {table} ({key}, tenant_id, dataset_id, record_json, created_at) "
                "VALUES (?,?,?,?,?)",
                (record[key], self.tenant_id, record["dataset_id"], json.dumps(record), record["created_at"]),
            )

    def _list_records(self, table: str) -> list[dict[str, Any]]:
        with self.storage.connect() as con:
            rows = con.execute(
                f"SELECT record_json FROM {table} WHERE tenant_id=? ORDER BY created_at DESC", (self.tenant_id,)
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def _get_record(self, table: str, key: str, value: str, label: str) -> dict[str, Any]:
        check_id(value, label)
        with self.storage.connect() as con:
            row = con.execute(
                f"SELECT record_json FROM {table} WHERE tenant_id=? AND {key}=?", (self.tenant_id, value)
            ).fetchone()
        if row is None:
            raise NotFound(f"{label.capitalize()} '{value}' not found.")
        return json.loads(row[0])

    def save_experiment(self, record: dict[str, Any]) -> None:
        self._save_record("experiments", "experiment_id", record)

    def list_experiments(self) -> list[dict[str, Any]]:
        return self._list_records("experiments")

    def get_experiment(self, experiment_id: str) -> dict[str, Any]:
        return self._get_record("experiments", "experiment_id", experiment_id, "experiment")

    def save_policy(self, record: dict[str, Any]) -> None:
        self._save_record("policies", "policy_id", record)

    def list_policies(self) -> list[dict[str, Any]]:
        return self._list_records("policies")

    def get_policy(self, policy_id: str) -> dict[str, Any]:
        return self._get_record("policies", "policy_id", policy_id, "policy")
