import type {
  Constraints,
  Dataset,
  DatasetSummary,
  Decision,
  Dimensions,
  Experiment,
  ExperimentDesign,
  ExperimentInput,
  Filters,
  Health,
  ImportRequest,
  ModelRecord,
  ObjectivePreset,
  ObservedExperiments,
  Overview,
  Policy,
  SegmentDetail,
  SegmentsResponse,
  SimulationResult,
  UploadInspection,
  ValidationReport,
} from "./types";

const TIMEOUT_MS = 60_000;

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

function messageFrom(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI request-validation errors
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg}`)
      .join("; ");
  }
  if (detail && typeof detail === "object" && "message" in detail) {
    return String((detail as { message: unknown }).message);
  }
  return `Request failed (${status})`;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(path, { ...init, signal: controller.signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") {
      throw new ApiError(0, `The server did not respond within ${TIMEOUT_MS / 1000}s.`);
    }
    throw new ApiError(0, "Cannot reach the API. Is the backend running on port 8000? (see README)");
  } finally {
    clearTimeout(timer);
  }
  if (res.status === 204) return undefined as T;
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* non-JSON body */
  }
  if (res.status === 401 && body && typeof body === "object" && (body as { detail?: unknown }).detail === "Sign in required.") {
    // Hosted demo: the session expired. Send the visitor back to the sign-in page.
    window.location.href = `/login?next=${encodeURIComponent(window.location.pathname)}`;
    throw new ApiError(401, "Your session has expired. Please sign in again.");
  }
  if (!res.ok) {
    const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : body;
    throw new ApiError(res.status, messageFrom(detail, res.status), detail);
  }
  return body as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

function query(params: Record<string, string | string[] | undefined | null>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v == null) continue;
    (Array.isArray(v) ? v : [v]).forEach((x) => q.append(k, x));
  }
  return q.toString();
}

export const api = {
  health: () => request<Health>("/health"),
  datasets: () => request<Dataset[]>("/api/v1/datasets"),
  createSynthetic: (body: Record<string, unknown> = {}) =>
    request<Dataset>("/api/v1/datasets/synthetic", json("POST", body)),
  deleteDataset: (id: string) => request<void>(`/api/v1/datasets/${id}`, { method: "DELETE" }),
  summary: (id: string) => request<DatasetSummary>(`/api/v1/datasets/${id}/summary`),
  overview: (id: string, filters: Filters = {}) =>
    request<Overview>(`/api/v1/datasets/${id}/overview?${query(filters)}`),
  upload: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<UploadInspection>("/api/v1/datasets/upload", { method: "POST", body: fd });
  },
  validate: (body: ImportRequest) => request<ValidationReport>("/api/v1/datasets/validate", json("POST", body)),
  importDataset: (body: ImportRequest) =>
    request<{ dataset: Dataset; report: ValidationReport }>("/api/v1/datasets/import", json("POST", body)),
  dimensions: (datasetId: string) => request<Dimensions>(`/api/v1/inventory/dimensions?${query({ dataset_id: datasetId })}`),
  segments: (datasetId: string, groupBy: string[], filters: Filters, start?: string, end?: string) =>
    request<SegmentsResponse>(
      `/api/v1/inventory/segments?${query({ dataset_id: datasetId, group_by: groupBy, start, end, ...filters })}`,
    ),
  segmentDetail: (datasetId: string, filters: Filters) =>
    request<SegmentDetail>("/api/v1/inventory/segment-detail", json("POST", { dataset_id: datasetId, filters })),
  objectives: () => request<ObjectivePreset[]>("/api/v1/simulation/objectives"),
  simulate: (body: {
    dataset_id: string;
    filters: Filters;
    current_floor: number | null;
    floor_range_min: number | null;
    floor_range_max: number | null;
    floor_range_step: number | null;
    method: string;
    constraints: Constraints;
  }) => request<SimulationResult>("/api/v1/simulation/run", json("POST", body)),
  train: (body: Record<string, unknown>) => request<ModelRecord>("/api/v1/models/train", json("POST", body)),
  models: (datasetId?: string) => request<ModelRecord[]>(`/api/v1/models?${query({ dataset_id: datasetId })}`),
  experimentDesign: (body: ExperimentInput) =>
    request<ExperimentDesign>("/api/v1/experiments/design", json("POST", body)),
  createExperiment: (body: ExperimentInput) => request<Experiment>("/api/v1/experiments", json("POST", body)),
  experiments: () => request<Experiment[]>("/api/v1/experiments"),
  simulateExperiment: (id: string) => request<Experiment>(`/api/v1/experiments/${id}/simulate`, { method: "POST" }),
  observedExperiments: (datasetId: string) =>
    request<ObservedExperiments>(`/api/v1/datasets/${datasetId}/observed-experiments`),
  policies: () => request<Policy[]>("/api/v1/policies"),
  createPolicy: (body: Record<string, unknown>) => request<Policy>("/api/v1/policies", json("POST", body)),
  setPolicyStatus: (id: string, status: Policy["status"]) =>
    request<Policy>(`/api/v1/policies/${id}/status`, json("POST", { status })),
  decide: (context: Record<string, string>, defaultFloor: number) =>
    request<Decision>("/api/v1/decisions/floor", json("POST", { context, default_floor: defaultFloor })),
  openapi: () => request<{ paths: Record<string, Record<string, { summary?: string; tags?: string[] }>> }>("/openapi.json"),
};
