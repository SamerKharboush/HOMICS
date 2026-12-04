// Typed client for the HepatoOmics API (apps/api, addendum §8.5).
// Bearer token from NEXT_PUBLIC_API_TOKEN, base from NEXT_PUBLIC_API_BASE.
// Every non-2xx response is parsed into an ApiError carrying the structured
// error envelope: { error: { code, message, details, job_id? } }.

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE?.replace(/\/$/, "") ?? "http://localhost:8000";

const TOKEN = process.env.NEXT_PUBLIC_API_TOKEN ?? "";

export interface ErrorBody {
  code: string;
  message: string;
  details: unknown;
  job_id?: string;
}

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;
  jobId?: string;

  constructor(status: number, body: ErrorBody) {
    super(body.message);
    this.name = "ApiError";
    this.status = status;
    this.code = body.code;
    this.details = body.details;
    this.jobId = body.job_id;
  }
}

export function isEngineNotAvailable(err: unknown): boolean {
  return err instanceof ApiError && err.status === 501 && err.code === "engine_not_available";
}

export interface Paged<T> {
  items: T[];
  next_cursor: string | null;
}

export type JobState =
  | "queued"
  | "running"
  | "cancelling"
  | "succeeded"
  | "failed"
  | "cancelled";

export interface Job {
  id: string;
  project_id: string;
  kind: string;
  params: Record<string, unknown>;
  state: JobState;
  progress: number;
  stage: string;
  checkpoint: Record<string, unknown> | null;
  error: ErrorBody | null;
  resumed_from: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface LogRecord {
  id: number;
  job_id: string;
  seq: number;
  message: string;
  created_at: string;
}

export interface Project {
  id: string;
  name: string;
}

export interface EvidenceNode {
  id: string;
  type: string;
  [key: string]: unknown;
}

export interface Provenance {
  source_id: string;
  source_type: string;
  source_url: string;
  evidence_type: string;
  study_id?: string | null;
  cohort_id?: string | null;
  sample_count?: number | null;
  statistical_result?: Record<string, unknown> | null;
  confidence?: number | null;
  extraction_method?: string | null;
  guideline_version?: string | null;
  created_at?: string;
}

export interface EvidenceEdge {
  source: string;
  target: string;
  relation: string;
  provenance: Provenance;
}

export interface ModelCardMetric {
  name: string;
  value: number;
  mlflow_run_id?: string | null;
  citation?: string | null;
}

export interface ModelCard {
  id: string;
  name: string;
  version: string;
  task: string;
  engine: string;
  cohort: string;
  split_protocol: string;
  metrics: ModelCardMetric[];
  limitations: string;
  intended_use: string;
  research_only_disclaimer: string;
  [key: string]: unknown;
}

export interface AuditRecord {
  id: number;
  actor: string;
  role: string;
  project_id?: string | null;
  resource: string;
  resource_id?: string | null;
  action: string;
  details?: Record<string, unknown>;
  created_at: string;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (TOKEN) headers.set("authorization", `Bearer ${TOKEN}`);
  if (init.body && !headers.has("content-type")) {
    headers.set("content-type", "application/json");
  }
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!res.ok) {
    let body: ErrorBody = {
      code: "http_error",
      message: `HTTP ${res.status}`,
      details: { status: res.status },
    };
    try {
      const parsed = (await res.json()) as { error?: ErrorBody };
      if (parsed?.error) body = parsed.error;
    } catch {
      // keep fallback envelope
    }
    throw new ApiError(res.status, body);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

function query(params: Record<string, string | number | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== "") sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export const api = {
  // -- shared ------------------------------------------------------------
  projects: (cursor?: string, limit?: number) =>
    request<Paged<Project>>(`/api/v1/projects${query({ cursor, limit })}`),
  jobs: (projectId?: string, cursor?: string, limit?: number) =>
    request<Paged<Job>>(`/api/v1/jobs${query({ project_id: projectId, cursor, limit })}`),
  job: (id: string) => request<Job>(`/api/v1/jobs/${id}`),
  jobLogs: (id: string, cursor?: string, limit?: number) =>
    request<Paged<LogRecord>>(`/api/v1/jobs/${id}/logs${query({ cursor, limit })}`),
  jobError: (id: string) => request<{ error: ErrorBody }>(`/api/v1/jobs/${id}/error`),
  cancelJob: (id: string) => request<Job>(`/api/v1/jobs/${id}/cancel`, { method: "POST" }),
  resumeJob: (id: string) => request<Job>(`/api/v1/jobs/${id}/resume`, { method: "POST" }),
  createJob: (body: unknown, idempotencyKey?: string) =>
    request<Job>("/api/v1/jobs", {
      method: "POST",
      body: JSON.stringify(body),
      headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
    }),

  // -- evidence ----------------------------------------------------------
  evidence: (namespace?: string, q?: string, cursor?: string, limit?: number) =>
    request<Paged<EvidenceNode>>(
      `/api/v1/evidence${query({ namespace, q, cursor, limit })}`,
    ),
  evidenceEntity: (id: string) =>
    request<{ node: EvidenceNode | null; edges: EvidenceEdge[] }>(
      `/api/v1/evidence/${encodeURIComponent(id)}`,
    ),
  audits: (cursor?: string, limit?: number) =>
    request<Paged<AuditRecord>>(`/api/v1/audits${query({ cursor, limit })}`),

  // -- model cards -------------------------------------------------------
  modelCards: (cursor?: string, limit?: number) =>
    request<Paged<ModelCard>>(`/api/v1/model-cards${query({ cursor, limit })}`),

  // -- P4 atlas / targets ------------------------------------------------
  scrnaCellTypes: () => request<unknown>("/api/v1/scrna/cell-types"),
  scrnaPathways: () => request<unknown>("/api/v1/scrna/pathways"),
  scrnaJob: (id: string) => request<Job>(`/api/v1/scrna/jobs/${id}`),
  target: (id: string) => request<unknown>(`/api/v1/targets/${encodeURIComponent(id)}`),
  targetEvidence: (id: string) =>
    request<{ target_id: string; edges: EvidenceEdge[] }>(
      `/api/v1/targets/${encodeURIComponent(id)}/evidence`,
    ),

  // -- P5 pgx ------------------------------------------------------------
  pgxAlleles: () => request<unknown>("/api/v1/pgx/alleles"),
  pgxDiplotypes: (gene: string) =>
    request<unknown>(`/api/v1/pgx/diplotypes/${encodeURIComponent(gene)}`),
  pgxPhenotypes: () => request<unknown>("/api/v1/pgx/phenotypes"),
  pgxPopulationSummary: () => request<unknown>("/api/v1/pgx/population-summary"),
  pgxAdverseEvents: () => request<unknown>("/api/v1/pgx/adverse-events"),
  pgxDrugEvidence: (id: string) =>
    request<unknown>(`/api/v1/pgx/drug-evidence/${encodeURIComponent(id)}`),

  // -- P6 hcc risk -------------------------------------------------------
  hccValidation: (id: string) =>
    request<unknown>(`/api/v1/hcc/validation/${encodeURIComponent(id)}`),
  hccRiskReport: (id: string) =>
    request<unknown>(`/api/v1/hcc/risk-reports/${encodeURIComponent(id)}`),
  hccModel: (id: string) =>
    request<unknown>(`/api/v1/hcc/models/${encodeURIComponent(id)}`),
};