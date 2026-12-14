// Types mirroring the backend API (see backend/app/api/schemas.py).

export type Filters = Record<string, string[]>;

export interface DataSource {
  kind: "synthetic" | "uploaded";
  label: string;
  detail: string;
}

export interface Provenance {
  field: string;
  status: "observed" | "derived" | "absent";
  source_column: string | null;
  rule: string | null;
}

export interface Dataset {
  dataset_id: string;
  name: string;
  source_kind: "synthetic" | "uploaded";
  source_granularity: string;
  stored_granularity: string;
  auction_type: string;
  currency: string;
  price_basis: string;
  provenance: Provenance[];
  row_count: number;
  created_at: string;
  has_bid_table: boolean;
  source_filename: string | null;
  time_start: string | null;
  time_end: string | null;
  timezone_note: string;
  below_floor_bids_censored: boolean | null;
  import_warnings: string[];
  generator: Record<string, unknown> | null;
}

export interface Capability {
  key: string;
  label: string;
  level: "full" | "partial" | "unsupported";
  supported: boolean;
  detail: string;
  requires: string[];
}

export interface Kpis {
  opportunities: number;
  filled: number | null;
  fill_rate: number | null;
  no_fill_rate: number | null;
  avg_winning_cpm: number | null;
  revenue: number | null;
  rpm: number | null;
  avg_bids: number | null;
}

export interface KpiRow {
  opportunities: number;
  fill_rate: number | null;
  no_fill_rate: number | null;
  avg_winning_cpm: number | null;
  revenue: number | null;
  rpm: number | null;
  avg_bids: number | null;
  [key: string]: unknown;
}

export interface Overview {
  dataset_id: string;
  data_source: DataSource;
  currency: string;
  unit_note: string;
  kpis: Kpis;
  definitions: Record<string, string>;
  price_basis: string;
  capabilities: Capability[];
  timeseries: (KpiRow & { period: string })[];
  timeseries_granularity?: string;
  floor_distribution: (KpiRow & { floor_band: string; share: number })[];
  by_inventory_type: (KpiRow & { inventory_type: string })[];
  by_device: (KpiRow & { device_type: string })[];
  top_segments: (KpiRow & { placement_id: string })[];
}

export interface DatasetSummary {
  dataset: Dataset;
  capabilities: Capability[];
  preview: Record<string, unknown>[];
  bid_rows: number | null;
  missing: Record<string, number>;
}

export interface ColumnProfile {
  name: string;
  inferred_type: string;
  missing_count: number;
  missing_pct: number;
  unique_count: number;
  sample_values: string[];
}

export interface CanonicalField {
  name: string;
  type: string;
  description: string;
  granularities: string[];
  is_price: boolean;
  is_money: boolean;
}

export interface UploadInspection {
  upload_id: string;
  filename: string;
  rows: number;
  delimiter: string;
  detected_format: string;
  columns: ColumnProfile[];
  preview: Record<string, string | null>[];
  suggested_mapping: Record<string, string>;
  suggested_granularity: "auction" | "bid" | "aggregate";
  suggested_options: Record<string, string>;
  format_notes: string[];
  canonical_fields: CanonicalField[];
}

export interface Issue {
  code: string;
  message: string;
  field: string | null;
  count: number | null;
  examples: string[];
}

export interface ValidationReport {
  ok: boolean;
  errors: Issue[];
  warnings: Issue[];
  info: Issue[];
  input_rows: number;
  valid_rows: number;
  dropped_rows: number;
  stored_granularity: string;
  price_basis: string;
  currency: string;
  provenance: Provenance[];
  capabilities: Capability[];
}

export interface ImportRequest {
  upload_id: string;
  mapping: Record<string, string>;
  granularity: string;
  price_unit: string;
  revenue_unit: string;
  auction_type: string;
  currency: string;
  timezone: string;
  derive_revenue_from_price: boolean;
  drop_invalid_rows: boolean;
  name?: string;
}

export interface Flag {
  key: string;
  label: string;
  detail: string;
}

export interface SegmentRow extends KpiRow {
  segment_key: string;
  rpm_cv: number | null;
  flags: Flag[];
  share_of_revenue: number | null;
}

export interface SegmentsResponse {
  group_by: string[];
  overall: Kpis;
  segments: SegmentRow[];
  total_segments: number;
  min_segment_obs: number;
  data_source: DataSource;
}

export interface Dimensions {
  dimensions: { key: string; label: string; values: { value: string; count: number }[] }[];
  derived_dimensions: { key: string; label: string }[];
  date_range: { start: string; end: string } | null;
}

export interface SegmentDetail {
  filters: Filters;
  kpis: Kpis;
  data_source: DataSource;
  timeseries: (KpiRow & { period: string })[];
  floor_bands: (KpiRow & { floor_band: string })[];
  bid_count_distribution: { bids: string; auctions: number }[];
  floor_stats: { median: number; p10: number; p90: number; distinct: number } | null;
  warnings: string[];
}

export type Objective = "conservative" | "balanced" | "aggressive";

export interface ObjectivePreset {
  objective: Objective;
  label: string;
  summary: string;
  max_fill_decline_pp: number;
  max_floor_change_pct: number;
  evidence_rule: string;
  min_uplift_pct: number;
}

export interface Constraints {
  objective: Objective;
  min_fill_rate: number;
  max_fill_decline_pp: number | null;
  max_floor_change_pct: number | null;
  floor_min: number;
  floor_max: number | null;
  min_observations: number;
}

export interface Candidate {
  floor: number;
  fill_rate: number;
  avg_cpm: number | null;
  rpm: number;
  n_obs: number;
  support_obs: number;
  evaluable: boolean;
  delta_rpm: number;
  delta_rpm_pct: number | null;
  delta_rpm_ci_low_pct: number | null;
  delta_rpm_ci_high_pct: number | null;
  delta_fill_pp: number;
  fill_ci_half_width_pp: number | null;
  notes: string[];
  is_baseline: boolean;
  violations: { code: string; message: string }[];
  meets_constraints: boolean;
  meets_evidence: boolean;
  eligible: boolean;
}

export interface Recommendation {
  segment: Filters;
  segment_label: string;
  current_floor: number;
  recommended_floor: number;
  action: "change_floor" | "retain_baseline";
  objective: Objective;
  constraints: Record<string, number | string | boolean | null>;
  baseline: { floor: number; fill_rate: number; avg_cpm: number | null; rpm: number; n_obs: number };
  expected: Record<string, number | null>;
  evidence: Record<string, unknown>;
  reason: string;
  fallback: string;
  limitations: string[];
}

export interface SimulationResult {
  dataset_id: string;
  data_source: DataSource;
  result_kind: "simulation" | "model_prediction";
  segment: Filters;
  segment_label: string;
  currency: string;
  observed: Kpis;
  current_floor: number;
  method: {
    method: "replay" | "model";
    label: string;
    description: string;
    assumptions: string[];
    result_kind: string;
    replay_mode?: string;
    model_id?: string;
    model_version?: number;
  };
  objective: ObjectivePreset;
  candidates: Candidate[];
  recommendation: Recommendation;
  reconciliation?: {
    observed_rpm: number | null;
    replayed_rpm: number | null;
    observed_fill: number | null;
    replayed_fill: number | null;
    rpm_gap_pct: number | null;
    note: string;
  } | null;
  observed_floor_range?: [number, number];
}

export interface ModelRecord {
  model_id: string;
  dataset_id: string;
  dataset_name?: string;
  data_source?: string;
  version: number;
  status: "trained" | "baseline_only" | "insufficient_data" | "failed";
  message: string;
  created_at: string;
  usable_for_simulation: boolean;
  reasons?: string[];
  params?: Record<string, number>;
  validation?: {
    strategy: string;
    cutoff: string | null;
    train_period: [string, string] | null;
    valid_period: [string, string] | null;
    train_rows: number;
    valid_rows: number;
    valid_fraction: number;
  };
  features?: { categorical: string[]; numeric: string[]; descriptions: Record<string, string> };
  fill_model?: {
    target: string;
    families: Record<string, ClassMetrics>;
    selected: string;
    calibration: { bin: string; n: number; mean_predicted: number; observed_rate: number }[];
    ece: number | null;
  };
  price_model?: {
    target: string;
    unit: string;
    families: Record<string, RegMetrics>;
    selected: string;
  } | null;
  bid_model?: { target: string; metrics: RegMetrics; note: string } | null;
  revenue_check?: {
    observed_rpm: number | null;
    predicted_rpm: number | null;
    relative_error: number | null;
    note: string;
  } | null;
  segment_evaluation?: {
    segment: string;
    n: number;
    observed_fill: number | null;
    predicted_fill: number | null;
    log_loss: number | null;
    observed_rpm: number | null;
    predicted_rpm: number | null;
  }[];
  segment_by?: string | null;
  floor_range?: [number, number];
  distinct_floors?: number;
  warnings?: string[];
  limitations?: string[];
  training_seconds?: number;
}

export interface ClassMetrics {
  n: number;
  positive_rate: number;
  log_loss: number;
  brier: number;
  reference_log_loss: number;
  reference_brier: number;
  auc: number | null;
}

export interface RegMetrics {
  n: number;
  mae: number;
  median_ae: number;
  reference_mae: number;
  mean_actual: number;
  mean_predicted: number;
}

export interface ExperimentInput {
  name: string;
  dataset_id: string;
  filters: Filters;
  baseline_floor: number;
  treatment_floor: number;
  treatment_allocation: number;
  start_date: string | null;
  end_date: string | null;
  primary_metric: "rpm" | "fill_rate" | "avg_winning_cpm";
  minimum_detectable_effect_pct: number;
  rollback: { min_fill_rate: number; max_revenue_decline_pct: number; min_samples_before_check: number };
}

export interface ExperimentDesign {
  available: boolean;
  reason?: string;
  basis?: string;
  baseline_rpm?: number;
  rpm_std_per_auction?: number;
  minimum_detectable_effect_pct?: number;
  required_total_auctions?: number | null;
  required_treatment_auctions?: number | null;
  segment_daily_auctions?: number | null;
  estimated_days?: number | null;
  note?: string;
}

export interface ArmMetrics {
  auctions: number;
  fill_rate: number | null;
  avg_winning_cpm: number | null;
  rpm: number | null;
  revenue: number | null;
  floor: number;
}

export interface SimulatedExperiment {
  result_kind: "simulated_experiment";
  data_source: DataSource;
  label: string;
  segment_label: string;
  arms: { control: ArmMetrics; treatment: ArmMetrics };
  rpm_difference: {
    diff: number | null;
    ci_low: number | null;
    ci_high: number | null;
    p_value: number | null;
    relative_pct: number | null;
    relative_ci_low_pct: number | null;
    relative_ci_high_pct: number | null;
    test: string;
  };
  powered: boolean;
  conclusion: string;
  srm: { p_value: number; configured_allocation: number; observed_allocation: number; mismatch: boolean };
  guardrails: {
    timeline: {
      date: string;
      treatment_auctions: number;
      control_auctions: number;
      treatment_rpm: number | null;
      control_rpm: number | null;
      relative_rpm_delta_pct: number | null;
      treatment_fill: number | null;
      control_fill: number | null;
      guardrails_checked: boolean;
      breach: string | null;
    }[];
    rollback_triggered: boolean;
    rollback_date: string | null;
    rollback_reason: string | null;
    action: string;
  };
  caveats: string[];
}

export interface Experiment {
  experiment_id: string;
  name: string;
  dataset_id: string;
  status: string;
  config: ExperimentInput & { salt: string; assignment: string };
  design: ExperimentDesign;
  simulated_result: SimulatedExperiment | null;
  observed_result: unknown;
  created_at: string;
  notice?: string;
}

export interface ObservedArm {
  arm: string;
  auctions: number;
  median_floor: number | null;
  fill_rate: number | null;
  avg_winning_cpm: number | null;
  rpm: number | null;
  is_control: boolean;
  rpm_vs_control_pct?: number | null;
  ci_low_pct?: number | null;
  ci_high_pct?: number | null;
  p_value?: number | null;
}

export interface ObservedExperiments {
  available: boolean;
  reason?: string;
  label?: string;
  data_source?: DataSource;
  experiments: {
    experiment_id: string;
    auctions: number;
    arms: ObservedArm[];
    period: { start: string; end: string } | null;
    note: string;
  }[];
}

export interface Policy {
  policy_id: string;
  dataset_id: string;
  name: string;
  segment: Filters;
  floor: number;
  baseline_floor: number;
  status: "draft" | "active" | "paused" | "rolled_back";
  created_at: string;
  history?: { at: string; status: string; note: string }[];
}

export interface Decision {
  floor: number;
  source: "policy" | "fallback_default" | "fallback_timeout";
  policy_id: string | null;
  reason: string;
  server_latency_ms: number;
  demo_notice: string;
}

export interface Health {
  status: string;
  version: string;
  demo_mode: boolean;
  authentication: string;
}
