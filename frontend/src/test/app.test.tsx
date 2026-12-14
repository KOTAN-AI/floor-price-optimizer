import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { SourceBadge } from "../components/ui";
import { fmtMoney, fmtPct, fmtSignedPct } from "../lib/format";
import { mockFetch, overview, simulation, syntheticDataset, uploadedDataset } from "./fixtures";

const renderAt = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("format", () => {
  it("formats metrics and missing values", () => {
    expect(fmtPct(0.7783)).toBe("77.8%");
    expect(fmtMoney(1.478, "USD", 3)).toBe("$1.478");
    expect(fmtSignedPct(12)).toBe("+12.0%");
    expect(fmtPct(null)).toBe("—");
    expect(fmtMoney(undefined)).toBe("—");
  });
});

describe("data-source labelling", () => {
  it("distinguishes synthetic, uploaded, simulated and predicted results", () => {
    const { rerender } = render(<SourceBadge source={overview.data_source} />);
    expect(screen.getByText(/Demo data/)).toBeInTheDocument();
    rerender(<SourceBadge source={{ kind: "uploaded", label: "", detail: "" }} kind="simulation" />);
    expect(screen.getByText(/Uploaded historical data/)).toBeInTheDocument();
    expect(screen.getByText("Simulated scenario")).toBeInTheDocument();
    rerender(<SourceBadge kind="model_prediction" />);
    expect(screen.getByText("Model prediction")).toBeInTheDocument();
  });

  it("shows the demo-data banner for demo data and not for uploaded data", async () => {
    mockFetch([["/api/v1/datasets/ds_syn/overview", () => overview], ["/api/v1/datasets", () => [syntheticDataset]]]);
    const { unmount } = renderAt("/");
    expect(await screen.findAllByText(/generated for illustration, not customer observations/)).not.toHaveLength(0);
    unmount();
    mockFetch([
      ["/api/v1/datasets/ds_up/overview", () => ({ ...overview, data_source: { kind: "uploaded", label: "", detail: "" } })],
      ["/api/v1/datasets", () => [uploadedDataset]],
    ]);
    renderAt("/");
    expect(await screen.findByText("120,000")).toBeInTheDocument();
    expect(screen.queryByText(/generated for illustration, not customer observations/)).not.toBeInTheDocument();
  });
});

describe("overview", () => {
  it("offers to load demo data when nothing is loaded", async () => {
    const calls = mockFetch([
      ["/api/v1/datasets/synthetic", () => syntheticDataset],
      ["/api/v1/datasets/ds_syn/overview", () => overview],
      ["/api/v1/datasets", () => (calls.some((c) => c.url.includes("synthetic")) ? [syntheticDataset] : [])],
    ]);
    renderAt("/");
    const btn = await screen.findByRole("button", { name: "Load demo data" });
    await userEvent.click(btn);
    expect(await screen.findByText("77.8%")).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/datasets/synthetic") && c.init?.method === "POST")).toBe(true);
  });

  it("renders KPIs computed by the API", async () => {
    mockFetch([["/api/v1/datasets/ds_syn/overview", () => overview], ["/api/v1/datasets", () => [syntheticDataset]]]);
    renderAt("/");
    expect(await screen.findByText("120,000")).toBeInTheDocument();
    expect(screen.getByText("$1.478")).toBeInTheDocument();
    expect(screen.getByText("nw-article-mrec")).toBeInTheDocument();
  });

  it("shows a clear error when the API is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent(/Cannot reach the API/);
  });
});

describe("inventory filters", () => {
  it("sends selected filters to the segments endpoint", async () => {
    const calls = mockFetch([
      ["/api/v1/inventory/dimensions", () => ({
        dimensions: [{ key: "country", label: "Geography", values: [{ value: "US", count: 10 }, { value: "GB", count: 5 }] }],
        derived_dimensions: [], date_range: null,
      })],
      ["/api/v1/inventory/segments", () => ({
        group_by: ["placement_id", "country"], overall: overview.kpis, total_segments: 0, min_segment_obs: 1000,
        data_source: overview.data_source, segments: [],
      })],
      ["/api/v1/datasets", () => [syntheticDataset]],
    ]);
    renderAt("/inventory");
    await userEvent.click(await screen.findByRole("button", { name: "Filter Geography" }));
    await userEvent.click(screen.getByRole("checkbox", { name: /GB/ }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("/inventory/segments") && c.url.includes("country=GB"))).toBe(true));
  });
});

describe("simulator", () => {
  it("shows the recommendation and re-runs when the objective changes", async () => {
    const calls = mockFetch([
      ["/api/v1/simulation/objectives", () => [
        { objective: "conservative", label: "Conservative", summary: "c", max_fill_decline_pp: 2, max_floor_change_pct: 20, evidence_rule: "ci_lower_positive", min_uplift_pct: 0 },
        { objective: "balanced", label: "Balanced", summary: "b", max_fill_decline_pp: 5, max_floor_change_pct: 40, evidence_rule: "min_uplift", min_uplift_pct: 1 },
        { objective: "aggressive", label: "Aggressive", summary: "a", max_fill_decline_pp: 12, max_floor_change_pct: 100, evidence_rule: "positive", min_uplift_pct: 0 },
      ]],
      ["/api/v1/inventory/dimensions", () => ({ dimensions: [], derived_dimensions: [], date_range: null })],
      ["/api/v1/simulation/run", (_u, init) => simulation(JSON.parse(String(init?.body)).constraints.objective)],
      ["/api/v1/datasets", () => [syntheticDataset]],
    ]);
    renderAt("/simulator");
    expect(await screen.findByText(/has the highest estimated revenue/)).toBeInTheDocument();
    expect(screen.getByText("Simulated scenario")).toBeInTheDocument();
    expect(screen.getAllByText("+12.0%").length).toBeGreaterThan(0);

    await userEvent.click(screen.getByRole("radio", { name: /Conservative/ }));
    await waitFor(() => {
      const last = calls.filter((c) => c.url.includes("/simulation/run")).at(-1)!;
      expect(JSON.parse(String(last.init?.body)).constraints.objective).toBe("conservative");
    });
  });

  it("sends user constraints to the API", async () => {
    const calls = mockFetch([
      ["/api/v1/simulation/objectives", () => []],
      ["/api/v1/inventory/dimensions", () => ({ dimensions: [], derived_dimensions: [], date_range: null })],
      ["/api/v1/simulation/run", () => simulation()],
      ["/api/v1/datasets", () => [syntheticDataset]],
    ]);
    renderAt("/simulator");
    await screen.findByText(/has the highest estimated revenue/);
    const minFill = screen.getByLabelText("Min fill rate");
    await userEvent.clear(minFill);
    await userEvent.type(minFill, "70");
    await waitFor(() => {
      const last = calls.filter((c) => c.url.includes("/simulation/run")).at(-1)!;
      expect(JSON.parse(String(last.init?.body)).constraints.min_fill_rate).toBeCloseTo(0.7);
    });
  });

  it("surfaces unsupported-analysis errors from the API", async () => {
    mockFetch([
      ["/api/v1/simulation/objectives", () => []],
      ["/api/v1/inventory/dimensions", () => ({ dimensions: [], derived_dimensions: [], date_range: null })],
      ["/api/v1/simulation/run", () => new Response(JSON.stringify({ detail: "Offline replay is not supported for this dataset." }), { status: 422 })],
      ["/api/v1/datasets", () => [uploadedDataset]],
    ]);
    renderAt("/simulator");
    expect(await screen.findByRole("alert")).toHaveTextContent("Offline replay is not supported");
  });
});

describe("upload workflow", () => {
  it("inspects a file, pre-fills the mapping and shows validation errors", async () => {
    const calls = mockFetch([
      ["/api/v1/datasets/upload", () => ({
        upload_id: "up_1", filename: "a.csv", rows: 2, delimiter: ",", detected_format: "generic",
        columns: [
          { name: "auction_id", inferred_type: "string", missing_count: 0, missing_pct: 0, unique_count: 2, sample_values: ["a1"] },
          { name: "price_paid", inferred_type: "number", missing_count: 1, missing_pct: 50, unique_count: 1, sample_values: ["1.8"] },
        ],
        preview: [{ auction_id: "a1", price_paid: "1.8" }, { auction_id: "a2", price_paid: null }],
        suggested_mapping: { event_id: "auction_id", clearing_price: "price_paid" },
        suggested_granularity: "auction", suggested_options: {}, format_notes: [],
        canonical_fields: [
          { name: "event_id", type: "string", description: "id", granularities: ["auction", "bid"], is_price: false, is_money: false },
          { name: "clearing_price", type: "float", description: "paid", granularities: ["auction"], is_price: true, is_money: false },
        ],
      })],
      ["/api/v1/datasets/validate", () => ({
        ok: false, input_rows: 2, valid_rows: 0, dropped_rows: 0, stored_granularity: "auction", price_basis: "none", currency: "USD",
        provenance: [], capabilities: [], warnings: [], info: [],
        errors: [{ code: "negative_value", message: "'price_paid' has negative values.", field: "clearing_price", count: 1, examples: ["row 3: '-1'"] }],
      })],
      ["/api/v1/datasets", () => []],
    ]);
    renderAt("/data");
    const file = new File(["auction_id,price_paid\na1,1.8\n"], "a.csv", { type: "text/csv" });
    await userEvent.upload(await screen.findByLabelText("CSV file"), file);
    await userEvent.click(screen.getByRole("button", { name: "Inspect file" }));
    expect(await screen.findByLabelText("Source column for clearing_price")).toHaveValue("price_paid");
    await userEvent.click(screen.getByRole("button", { name: "Validate" }));
    const err = await screen.findByText(/has negative values/);
    expect(err).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import dataset" })).toBeDisabled();
    const body = JSON.parse(String(calls.find((c) => c.url.includes("/validate"))!.init!.body));
    expect(body.mapping).toEqual({ event_id: "auction_id", clearing_price: "price_paid" });
    expect(within(document.body).getByText(/Validation failed/)).toBeInTheDocument();
  });
});
