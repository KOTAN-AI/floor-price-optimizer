"""Pydantic request and response models for the public API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..domain.policy import Objective
from ..domain.schema import DIMENSIONS, AuctionType, Granularity
from ..domain.units import PriceUnit, RevenueUnit

Filters = dict[str, list[str]]


def _check_filters(v: Filters | None) -> Filters:
    v = v or {}
    for k in v:
        if k not in DIMENSIONS:
            raise ValueError(f"Unknown dimension '{k}'. Allowed: {', '.join(DIMENSIONS)}.")
    return {k: [str(x) for x in vals] for k, vals in v.items() if vals}


class Open(BaseModel):
    """Response model that documents key fields but allows richer nested detail."""

    model_config = ConfigDict(extra="allow")


# ---------------------------------------------------------------- health
class Health(BaseModel):
    status: Literal["ok"]
    version: str
    demo_mode: bool
    authentication: str


# ---------------------------------------------------------------- datasets
class DatasetOut(Open):
    dataset_id: str
    name: str
    source_kind: Literal["synthetic", "uploaded"]
    stored_granularity: str
    auction_type: str
    currency: str
    row_count: int
    created_at: str


class SyntheticRequest(BaseModel):
    n_events: int = Field(120_000, ge=1_000, le=1_000_000)
    n_days: int = Field(28, ge=7, le=120)
    seed: int = Field(7, ge=0)
    n_publishers: int = Field(3, ge=1, le=3)
    auction_type: Literal["first_price", "second_price"] = "second_price"
    floor_multiplier: float = Field(1.0, ge=0.1, le=5.0)
    bidder_participation: float = Field(1.0, ge=0.1, le=5.0)
    bid_dispersion: float = Field(1.0, ge=0.1, le=5.0)
    demand_regimes: bool = True
    floor_test_share: float = Field(0.12, ge=0.0, le=0.5)
    name: str | None = None


class UploadInspection(Open):
    upload_id: str
    filename: str
    rows: int
    detected_format: str
    columns: list[dict[str, Any]]
    preview: list[dict[str, Any]]
    suggested_mapping: dict[str, str]
    suggested_granularity: str


class ImportRequest(BaseModel):
    upload_id: str
    mapping: dict[str, str]
    granularity: Granularity
    price_unit: PriceUnit = PriceUnit.CPM
    revenue_unit: RevenueUnit = RevenueUnit.CURRENCY
    auction_type: AuctionType = AuctionType.UNKNOWN
    currency: str = Field("USD", min_length=3, max_length=3)
    timezone: str = "UTC"
    derive_revenue_from_price: bool = False
    drop_invalid_rows: bool = False
    name: str | None = Field(None, max_length=120)


class ValidationReport(Open):
    ok: bool
    errors: list[dict[str, Any]]
    warnings: list[dict[str, Any]]
    info: list[dict[str, Any]]
    input_rows: int
    valid_rows: int
    dropped_rows: int
    capabilities: list[dict[str, Any]]


class ImportResult(BaseModel):
    dataset: DatasetOut
    report: ValidationReport


# ---------------------------------------------------------------- simulation & recommendations
class ConstraintsIn(BaseModel):
    objective: Objective = Objective.BALANCED
    min_fill_rate: float = Field(0.0, ge=0.0, le=1.0)
    max_fill_decline_pp: float | None = Field(None, ge=0.0, le=100.0)
    max_floor_change_pct: float | None = Field(None, ge=0.0, le=1000.0)
    max_floor_change_abs: float | None = Field(None, ge=0.0)
    floor_min: float = Field(0.0, ge=0.0)
    floor_max: float | None = Field(None, ge=0.0)
    min_observations: int = Field(1000, ge=0)


class SimulationRequestIn(BaseModel):
    dataset_id: str
    filters: Filters = Field(default_factory=dict, description="Segment definition: dimension -> allowed values.")
    current_floor: float | None = Field(None, ge=0.0, description="Baseline floor (CPM). Defaults to the median observed floor.")
    candidate_floors: list[float] | None = Field(None, max_length=200)
    floor_range_min: float | None = Field(None, ge=0.0)
    floor_range_max: float | None = Field(None, ge=0.0)
    floor_range_step: float | None = Field(None, gt=0.0)
    method: Literal["auto", "replay", "model"] = "auto"
    model_id: str | None = None
    constraints: ConstraintsIn = Field(default_factory=ConstraintsIn)

    @field_validator("filters")
    @classmethod
    def _validate_filters(cls, v: Filters | None) -> Filters:
        return _check_filters(v)


class SimulationResult(Open):
    dataset_id: str
    result_kind: str
    data_source: dict[str, Any]
    segment_label: str
    current_floor: float
    method: dict[str, Any]
    candidates: list[dict[str, Any]]
    recommendation: dict[str, Any]


class RecommendationOut(Open):
    segment: dict[str, Any]
    segment_label: str
    current_floor: float
    recommended_floor: float
    action: Literal["change_floor", "retain_baseline"]
    objective: str
    constraints: dict[str, Any]
    expected: dict[str, Any]
    evidence: dict[str, Any]
    reason: str
    fallback: str
    limitations: list[str]


# ---------------------------------------------------------------- inventory
class SegmentsOut(Open):
    group_by: list[str]
    segments: list[dict[str, Any]]
    total_segments: int


class SegmentDetailRequest(BaseModel):
    dataset_id: str
    filters: Filters = Field(default_factory=dict)
    @field_validator("filters")
    @classmethod
    def _validate_filters(cls, v: Filters | None) -> Filters:
        return _check_filters(v)


# ---------------------------------------------------------------- models
class TrainRequest(BaseModel):
    dataset_id: str
    valid_fraction: float = Field(0.2, ge=0.05, le=0.5)
    max_iter: int = Field(200, ge=10, le=1000)
    learning_rate: float = Field(0.08, gt=0.0, le=1.0)
    max_leaf_nodes: int = Field(31, ge=4, le=255)
    min_samples_leaf: int = Field(100, ge=5, le=10_000)
    seed: int = Field(0, ge=0)


class ModelOut(Open):
    model_id: str
    dataset_id: str
    version: int
    status: Literal["trained", "baseline_only", "insufficient_data", "failed"]
    message: str
    created_at: str
    usable_for_simulation: bool


# ---------------------------------------------------------------- experiments
class RollbackIn(BaseModel):
    min_fill_rate: float = Field(0.0, ge=0.0, le=1.0)
    max_revenue_decline_pct: float = Field(5.0, ge=0.0, le=100.0)
    min_samples_before_check: int = Field(2000, ge=0)


class ExperimentIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    dataset_id: str
    filters: Filters = Field(default_factory=dict)
    baseline_floor: float = Field(..., ge=0.0)
    treatment_floor: float = Field(..., ge=0.0)
    treatment_allocation: float = Field(0.05, gt=0.0, le=0.5,
                                        description="Share of eligible traffic in treatment. 5% is an illustrative "
                                                    "conservative default, not a universal recommendation.")
    start_date: str | None = None
    end_date: str | None = None
    primary_metric: Literal["rpm", "fill_rate", "avg_winning_cpm"] = "rpm"
    minimum_detectable_effect_pct: float = Field(3.0, ge=0.1, le=100.0)
    rollback: RollbackIn = Field(default_factory=RollbackIn)
    @field_validator("filters")
    @classmethod
    def _validate_filters(cls, v: Filters | None) -> Filters:
        return _check_filters(v)


class ExperimentOut(Open):
    experiment_id: str
    name: str
    dataset_id: str
    status: str
    config: dict[str, Any]
    design: dict[str, Any]
    simulated_result: dict[str, Any] | None = None
    observed_result: dict[str, Any] | None = None
    created_at: str


# ---------------------------------------------------------------- policies & decisions
class PolicyIn(BaseModel):
    dataset_id: str
    name: str | None = Field(None, max_length=120)
    segment: Filters = Field(default_factory=dict)
    floor: float = Field(..., ge=0.0)
    baseline_floor: float = Field(..., ge=0.0)
    source: dict[str, Any] | None = None
    @field_validator("segment")
    @classmethod
    def _validate_segment(cls, v: Filters | None) -> Filters:
        return _check_filters(v)


class PolicyStatusIn(BaseModel):
    status: Literal["draft", "active", "paused", "rolled_back"]
    note: str | None = Field(None, max_length=300)


class PolicyOut(Open):
    policy_id: str
    dataset_id: str
    name: str
    segment: dict[str, list[str]]
    floor: float
    baseline_floor: float
    status: str


class DecisionRequest(BaseModel):
    context: dict[str, str] = Field(..., description="Auction context, e.g. {placement_id, country, device_type}.")
    default_floor: float = Field(..., ge=0.0, description="Floor to use when no policy applies (your current floor).")


class DecisionOut(BaseModel):
    floor: float
    source: Literal["policy", "fallback_default", "fallback_timeout"]
    policy_id: str | None
    reason: str
    server_latency_ms: float
    demo_notice: str = "Demo decision service: no external auction system is changed."
