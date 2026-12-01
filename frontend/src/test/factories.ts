import type { HealthResponse, SystemInfoResponse } from "../api/contracts";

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
      max_rows_page: 1_000,
      sniff_sample_rows: 20_480,
    },
    import_roots: [{ id: "research", label: "Research imports" }],
    llm_mode: "off",
    ...overrides,
  };
}
