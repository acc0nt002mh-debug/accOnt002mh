import type {
  HealthResponse,
  ProjectOut,
  ProjectPage,
  SystemInfoResponse,
  WorkflowOut,
} from "../api/contracts";

export const PROJECT_ALPHA_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
export const PROJECT_BETA_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAW";

export function makeProjectResponse(
  overrides: Partial<ProjectOut> = {},
): ProjectOut {
  return {
    id: PROJECT_ALPHA_ID,
    name: "Alpha",
    description: null,
    status: "active",
    created_at: "2026-12-03T00:00:00Z",
    updated_at: "2026-12-03T00:00:00Z",
    counts: { sources: 0, datasets: 0, valid_versions: 0 },
    ...overrides,
  };
}

export function makeProjectPage(items: ProjectOut[] = []): ProjectPage {
  return { items, next_cursor: null, limit: 50 };
}

export function makeWorkflowResponse(overrides: Partial<WorkflowOut> = {}): WorkflowOut {
  const stages = [
    "intake",
    "canonical",
    "explore",
    "profile",
    "quality",
    "cleaning_proposal",
  ] as const;
  return {
    stages: stages.map((stage) => ({
      stage,
      status: "not_started" as const,
      detail_counts: {},
      reason_counts: [],
      source_details: [],
      source_details_truncated: false,
      next_action: null,
    })),
    next_stage: "intake",
    datasets: [],
    ...overrides,
  };
}

export function makeProjectNotFoundProblem(pid: string) {
  return {
    type: "urn:xadb:error:PROJECT_NOT_FOUND",
    title: "Project not found",
    status: 404,
    code: "PROJECT_NOT_FOUND",
    detail: "The requested project was not found.",
    instance: `/api/v1/projects/${pid}`,
    request_id: "01JTESTREQUEST0000000000000",
    retryable: false,
  };
}

export function makeHealthResponse(
  overrides: Partial<HealthResponse> = {},
): HealthResponse {
  return {
    status: "ok",
    api_version: "1.0",
    ...overrides,
  };
}

export function makeSystemInfoResponse(
  overrides: Partial<SystemInfoResponse> = {},
): SystemInfoResponse {
  return {
    app_version: "0.1.0",
    python: "3.11.9",
    duckdb: "1.4.0",
    pyarrow: "23.0.0",
    api_version: "1.0",
    limits: {
      max_upload_bytes: 1_048_576,
      sync_import_max_bytes: 1_048_576,
      max_rows_page: 1_000,
      sniff_sample_rows: 20_480,
    },
    import_roots: [{ id: "research", label: "Research imports" }],
    llm_mode: "off",
    ...overrides,
  };
}
