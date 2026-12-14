"""HTTP routes. Thin: validate input, resolve the tenant, call a service."""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile, status

from ..config import Settings
from ..domain.ingestion import ImportOptions
from ..domain.policy import OBJECTIVE_PRESETS, PolicyConstraints
from ..domain.schema import DIMENSIONS, AuctionType
from ..domain.synthetic import SyntheticConfig
from ..modeling.training import TrainingParams
from ..services import analytics, datasets, experiments, models, policies, simulation
from ..storage.store import Storage, TenantStore, new_id, now_iso
from . import schemas as S

API_VERSION = "0.1.0"
router = APIRouter()
v1 = APIRouter(prefix="/api/v1")


# ------------------------------------------------------------------ dependencies
def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_storage(request: Request) -> Storage:
    return request.app.state.storage


def tenant_store(
    request: Request,
    x_api_key: Annotated[str | None, Header(description="API key. Optional only in local demo mode.")] = None,
) -> TenantStore:
    """Resolve the tenant from an API key -- never from a client-supplied tenant id.

    In demo mode, requests without a key act as the demo tenant. Demo mode is a
    local convenience, not authentication.
    """
    settings: Settings = request.app.state.settings
    storage: Storage = request.app.state.storage
    if x_api_key:
        tenant = settings.api_keys.get(x_api_key)
        if tenant is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key.")
        return storage.for_tenant(tenant)
    if settings.demo_mode:
        return storage.for_tenant(settings.demo_tenant)
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "An X-API-Key header is required.")


Store = Annotated[TenantStore, Depends(tenant_store)]
Cfg = Annotated[Settings, Depends(get_settings)]


def _filters_from_query(request: Request) -> dict[str, list[str]]:
    q = request.query_params
    return {d: q.getlist(d) for d in DIMENSIONS if q.getlist(d)}


# ------------------------------------------------------------------ health
@router.get("/health", response_model=S.Health, tags=["system"])
def health(settings: Cfg) -> dict[str, Any]:
    return {"status": "ok", "version": API_VERSION, "demo_mode": settings.demo_mode,
            "authentication": ("demo mode: requests without an API key act as the demo tenant — not safe for "
                               "shared or public deployment") if settings.demo_mode else "API key required"}


# ------------------------------------------------------------------ datasets
@v1.get("/datasets", response_model=list[S.DatasetOut], tags=["datasets"])
def list_datasets(store: Store) -> list[dict]:
    return [m.to_dict() for m in store.list_datasets()]


@v1.post("/datasets/synthetic", response_model=S.DatasetOut, status_code=201, tags=["datasets"],
         summary="Generate and load the demo dataset")
def create_synthetic(body: S.SyntheticRequest, store: Store) -> dict:
    cfg = SyntheticConfig(**body.model_dump(exclude={"name", "auction_type"}),
                          auction_type=AuctionType(body.auction_type))
    return datasets.create_synthetic(store, cfg, body.name).to_dict()


@v1.post("/datasets/upload", response_model=S.UploadInspection, status_code=201, tags=["datasets"],
         summary="Upload a CSV and get column profiles plus a suggested field mapping")
async def upload(store: Store, settings: Cfg, file: UploadFile = File(...)) -> dict:
    content = await file.read(settings.max_upload_bytes + 1)
    return datasets.inspect_upload(store, content, file.filename or "", settings.max_upload_bytes)


def _opts(body: S.ImportRequest) -> ImportOptions:
    return ImportOptions(mapping=body.mapping, granularity=body.granularity, price_unit=body.price_unit,
                         revenue_unit=body.revenue_unit, auction_type=body.auction_type, currency=body.currency,
                         timezone=body.timezone, derive_revenue_from_price=body.derive_revenue_from_price,
                         drop_invalid_rows=body.drop_invalid_rows)


@v1.post("/datasets/validate", response_model=S.ValidationReport, tags=["datasets"],
         summary="Validate a mapping without importing")
def validate(body: S.ImportRequest, store: Store, settings: Cfg) -> dict:
    return datasets.validate_upload(store, body.upload_id, _opts(body), settings.max_upload_bytes)


@v1.post("/datasets/import", response_model=S.ImportResult, status_code=201, tags=["datasets"],
         responses={422: {"description": "Validation failed; body contains the report"}})
def import_dataset(body: S.ImportRequest, store: Store, settings: Cfg) -> dict:
    meta, report = datasets.import_upload(store, body.upload_id, _opts(body), body.name, settings.max_upload_bytes)
    if meta is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            {"message": "Validation failed; nothing was imported.", "report": report})
    return {"dataset": meta.to_dict(), "report": report}


@v1.get("/datasets/{dataset_id}", response_model=S.DatasetOut, tags=["datasets"])
def get_dataset(dataset_id: str, store: Store) -> dict:
    return store.get_dataset_meta(dataset_id).to_dict()


@v1.delete("/datasets/{dataset_id}", status_code=204, tags=["datasets"])
def delete_dataset(dataset_id: str, store: Store) -> None:
    store.delete_dataset(dataset_id)


@v1.get("/datasets/{dataset_id}/summary", tags=["datasets"],
        summary="Dataset metadata, capabilities, provenance and preview")
def dataset_summary(dataset_id: str, store: Store) -> dict:
    return datasets.dataset_summary(store.load_dataset(dataset_id))


@v1.get("/datasets/{dataset_id}/overview", tags=["analytics"],
        summary="Dashboard KPIs, time series, floor distribution and segment breakdowns")
def dataset_overview(dataset_id: str, request: Request, store: Store) -> dict:
    return analytics.overview(store.load_dataset(dataset_id), _filters_from_query(request))


# ------------------------------------------------------------------ inventory
@v1.get("/inventory/dimensions", tags=["inventory"])
def inventory_dimensions(store: Store, dataset_id: str = Query(...)) -> dict:
    return analytics.dimensions(store.load_dataset(dataset_id))


@v1.get("/inventory/segments", response_model=S.SegmentsOut, tags=["inventory"],
        summary="Segment performance. Filter with repeated dimension params, e.g. ?country=US&country=GB")
def inventory_segments(request: Request, store: Store, dataset_id: str = Query(...),
                       group_by: list[str] = Query(["placement_id"]), start: str | None = None,
                       end: str | None = None) -> dict:
    return analytics.segments(store.load_dataset(dataset_id), group_by, _filters_from_query(request), start, end)


@v1.post("/inventory/segment-detail", tags=["inventory"], summary="Drill-down for one segment")
def inventory_segment_detail(body: S.SegmentDetailRequest, store: Store) -> dict:
    return analytics.segment_detail(store.load_dataset(body.dataset_id), body.filters)


# ------------------------------------------------------------------ simulation & recommendations
@v1.get("/simulation/objectives", tags=["simulation"], summary="Objective presets and their exact constraints")
def objectives() -> list[dict]:
    return [p.to_dict() for p in OBJECTIVE_PRESETS.values()]


def _simulate(body: S.SimulationRequestIn, store: TenantStore) -> dict:
    ds = store.load_dataset(body.dataset_id)
    req = simulation.SimulationRequest(
        dataset_id=body.dataset_id, filters=body.filters, current_floor=body.current_floor,
        candidate_floors=body.candidate_floors, floor_range_min=body.floor_range_min,
        floor_range_max=body.floor_range_max, floor_range_step=body.floor_range_step, method=body.method,
        model_id=body.model_id, constraints=PolicyConstraints(**body.constraints.model_dump()),
    )
    return simulation.run(ds, req, lambda mid: models.lookup_for_simulation(store, body.dataset_id, mid))


@v1.post("/simulation/run", response_model=S.SimulationResult, tags=["simulation"],
         summary="Evaluate candidate floors for a segment and apply the policy engine")
def run_simulation(body: S.SimulationRequestIn, store: Store) -> dict:
    return _simulate(body, store)


@v1.post("/recommendations", response_model=S.RecommendationOut, tags=["simulation"],
         summary="Structured floor recommendation for a segment (same engine as the simulator)")
def recommendation(body: S.SimulationRequestIn, store: Store) -> dict:
    return _simulate(body, store)["recommendation"]


# ------------------------------------------------------------------ models
@v1.post("/models/train", response_model=S.ModelOut, status_code=201, tags=["models"],
         summary="Train fill and price models with a chronological holdout")
def train_model(body: S.TrainRequest, store: Store) -> dict:
    ds = store.load_dataset(body.dataset_id)
    params = TrainingParams(**body.model_dump(exclude={"dataset_id"}))
    return models.train_model(store, ds, params)


@v1.get("/models", response_model=list[S.ModelOut], tags=["models"])
def list_models(store: Store, dataset_id: str | None = None) -> list[dict]:
    return store.list_models(dataset_id)


@v1.get("/models/{model_id}", response_model=S.ModelOut, tags=["models"])
def get_model(model_id: str, store: Store) -> dict:
    return store.get_model(model_id)


# ------------------------------------------------------------------ experiments
def _exp_config(body: S.ExperimentIn, salt: str = "") -> experiments.ExperimentConfig:
    d = body.model_dump()
    rb = experiments.RollbackConditions(**d.pop("rollback"))
    return experiments.ExperimentConfig(**d, rollback=rb, salt=salt)


@v1.post("/experiments/design", tags=["experiments"], summary="Sample size and duration estimate (no record created)")
def experiment_design(body: S.ExperimentIn, store: Store) -> dict:
    cfg = _exp_config(body)
    cfg.validate()
    return experiments.design(store.load_dataset(body.dataset_id), cfg)


@v1.post("/experiments", response_model=S.ExperimentOut, status_code=201, tags=["experiments"])
def create_experiment(body: S.ExperimentIn, store: Store) -> dict:
    exp_id = new_id("exp")
    cfg = _exp_config(body, experiments.new_salt(body.name, body.filters, body.baseline_floor, body.treatment_floor))
    cfg.validate()
    ds = store.load_dataset(body.dataset_id)
    rec = {"experiment_id": exp_id, "name": body.name, "dataset_id": body.dataset_id, "status": "configured",
           "config": {**body.model_dump(), "salt": cfg.salt,
                      "assignment": "Deterministic hash of auction id + experiment salt; independent of "
                                    "inventory attributes and outcomes."},
           "design": experiments.design(ds, cfg), "simulated_result": None, "observed_result": None,
           "created_at": now_iso(),
           "notice": "Configuration only. This demo does not route live traffic or change real floors."}
    store.save_experiment(rec)
    return rec


@v1.get("/experiments", response_model=list[S.ExperimentOut], tags=["experiments"])
def list_experiments(store: Store) -> list[dict]:
    return store.list_experiments()


@v1.get("/experiments/{experiment_id}", response_model=S.ExperimentOut, tags=["experiments"])
def get_experiment(experiment_id: str, store: Store) -> dict:
    return store.get_experiment(experiment_id)


@v1.post("/experiments/{experiment_id}/simulate", response_model=S.ExperimentOut, tags=["experiments"],
         summary="Run a simulated experiment on historical bids, with guardrail monitoring")
def simulate_experiment(experiment_id: str, store: Store) -> dict:
    rec = store.get_experiment(experiment_id)
    c = dict(rec["config"])
    salt = c.pop("salt")
    c.pop("assignment", None)
    rb = experiments.RollbackConditions(**c.pop("rollback"))
    cfg = experiments.ExperimentConfig(**c, rollback=rb, salt=salt)
    result = experiments.simulate(store.load_dataset(rec["dataset_id"]), cfg)
    rec["simulated_result"] = result
    rec["status"] = "simulated_rolled_back" if result["guardrails"]["rollback_triggered"] else "simulated"
    store.save_experiment(rec)
    return rec


@v1.get("/datasets/{dataset_id}/observed-experiments", tags=["experiments"],
        summary="Experiments recorded in the dataset itself (experiment_id / floor_policy_id)")
def observed(dataset_id: str, store: Store) -> dict:
    return experiments.observed_experiments(store.load_dataset(dataset_id))


# ------------------------------------------------------------------ policies & decisions
@v1.post("/policies", response_model=S.PolicyOut, status_code=201, tags=["decisions"])
def create_policy(body: S.PolicyIn, store: Store) -> dict:
    return policies.create_policy(store, body.model_dump())


@v1.get("/policies", response_model=list[S.PolicyOut], tags=["decisions"])
def list_policies(store: Store) -> list[dict]:
    return store.list_policies()


@v1.post("/policies/{policy_id}/status", response_model=S.PolicyOut, tags=["decisions"],
         summary="Activate, pause or roll back a policy (demo: affects only this app's decision endpoint)")
def policy_status(policy_id: str, body: S.PolicyStatusIn, store: Store) -> dict:
    return policies.set_status(store, policy_id, body.status, body.note)


@v1.post("/decisions/floor", response_model=S.DecisionOut, tags=["decisions"],
         summary="Low-latency floor decision for one auction context, with safe fallback")
def decide(body: S.DecisionRequest, store: Store, settings: Cfg) -> dict:
    t0 = time.perf_counter()
    out = policies.decide(store, body.context, body.default_floor, settings.decision_timeout_ms)
    out["server_latency_ms"] = round((time.perf_counter() - t0) * 1000, 4)
    return out
