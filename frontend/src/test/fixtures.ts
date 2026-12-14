import { vi } from "vitest";
import type { Dataset, Overview, SimulationResult } from "../api/types";

export const syntheticDataset: Dataset = {
  dataset_id: "ds_syn",
  name: "Demo data (120,000 auctions, seed 7)",
  source_kind: "synthetic",
  source_granularity: "bid",
  stored_granularity: "auction",
  auction_type: "second_price",
  currency: "USD",
  price_basis: "clearing_price",
  provenance: [],
  row_count: 120000,
  created_at: "2026-10-12T10:00:00+00:00",
  has_bid_table: true,
  source_filename: null,
  time_start: "2026-08-03T00:00:00+00:00",
  time_end: "2026-08-30T23:59:00+00:00",
  timezone_note: "UTC",
  below_floor_bids_censored: false,
  import_warnings: [],
  generator: {},
};

export const uploadedDataset: Dataset = { ...syntheticDataset, dataset_id: "ds_up", name: "My logs", source_kind: "uploaded", source_filename: "logs.csv" };

export const overview: Overview = {
  dataset_id: "ds_syn",
  data_source: { kind: "synthetic", label: "Demo data", detail: "Demo data — generated for illustration, not customer observations." },
  currency: "USD",
  unit_note: "Prices are CPM in USD.",
  kpis: { opportunities: 120000, filled: 93396, fill_rate: 0.7783, no_fill_rate: 0.2217, avg_winning_cpm: 1.899, revenue: 177.37, rpm: 1.478, avg_bids: 3.99 },
  definitions: { rpm: "Revenue per 1,000 opportunities" },
  price_basis: "clearing_price",
  capabilities: [{ key: "fill_rate", label: "Fill rate", level: "full", supported: true, detail: "", requires: [] }],
  timeseries: [],
  floor_distribution: [],
  by_inventory_type: [],
  by_device: [],
  top_segments: [{ placement_id: "nw-article-mrec", opportunities: 18000, fill_rate: 0.84, no_fill_rate: 0.16, avg_winning_cpm: 1.76, revenue: 26.8, rpm: 1.476, avg_bids: 6 }],
};

export function simulation(objective: "conservative" | "balanced" | "aggressive" = "balanced"): SimulationResult {
  const cand = (floor: number, rpm: number, fill: number, eligible: boolean, is_baseline = false) => ({
    floor, fill_rate: fill, avg_cpm: rpm / fill, rpm, n_obs: 3839, support_obs: 3839, evaluable: true,
    delta_rpm: rpm - 1.031, delta_rpm_pct: ((rpm - 1.031) / 1.031) * 100, delta_rpm_ci_low_pct: 1, delta_rpm_ci_high_pct: 3,
    delta_fill_pp: (fill - 0.554) * 100, fill_ci_half_width_pp: 1, notes: [], is_baseline,
    violations: eligible || is_baseline ? [] : [{ code: "floor_change_too_large", message: "Moves the floor 52.0% (limit 40%)." }],
    meets_constraints: eligible, meets_evidence: eligible, eligible,
  });
  return {
    dataset_id: "ds_syn",
    data_source: overview.data_source,
    result_kind: "simulation",
    segment: { placement_id: ["nw-article-native"], country: ["US"] },
    segment_label: "Geography: US · Placement: nw-article-native",
    currency: "USD",
    observed: overview.kpis,
    current_floor: 1.5,
    method: { method: "replay", label: "Offline bid replay", description: "Replay.", assumptions: ["Bids fixed."], result_kind: "simulation", replay_mode: "full_bids" },
    objective: { objective, label: objective[0].toUpperCase() + objective.slice(1), summary: "", max_fill_decline_pp: 5, max_floor_change_pct: 40, evidence_rule: "min_uplift", min_uplift_pct: 1 },
    candidates: [cand(0.72, 1.164, 0.874, false), cand(0.9, 1.155, 0.807, true), cand(1.5, 1.031, 0.554, false, true)],
    recommendation: {
      segment: { placement_id: ["nw-article-native"], country: ["US"] },
      segment_label: "Geography: US · Placement: nw-article-native",
      current_floor: 1.5,
      recommended_floor: 0.9,
      action: "change_floor",
      objective,
      constraints: { min_fill_rate: 0, max_fill_decline_pp: 5 },
      baseline: { floor: 1.5, fill_rate: 0.554, avg_cpm: 1.86, rpm: 1.031, n_obs: 3839 },
      expected: { floor: 0.9, fill_rate: 0.807, avg_cpm: 1.43, rpm: 1.155, delta_rpm_pct: 12.0, delta_rpm_ci_low_pct: 10.1, delta_rpm_ci_high_pct: 14.0, delta_fill_pp: 25.3 },
      evidence: {},
      reason: "Floor 0.90 (from 1.50) has the highest estimated revenue per 1,000 opportunities.",
      fallback: "Reverts to 1.50.",
      limitations: ["Demo data: results are an illustrative scenario."],
    },
    reconciliation: { observed_rpm: 1.03, replayed_rpm: 1.03, observed_fill: 0.55, replayed_fill: 0.55, rpm_gap_pct: 0, note: "" },
  };
}

type Handler = (url: string, init?: RequestInit) => unknown;

/** Route fetch calls by URL substring. Records every call for assertions. */
export function mockFetch(routes: [string, Handler][]) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    const route = routes.find(([k]) => url.includes(k));
    if (!route) return new Response(JSON.stringify({ detail: `unmocked ${url}` }), { status: 404 });
    const body = route[1](url, init);
    if (body instanceof Response) return body;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return calls;
}
