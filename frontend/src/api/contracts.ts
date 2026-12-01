/**
 * Narrow frontend views of the documented SYS-1 and SYS-2 contracts.
 * These are not generated API schemas. P0-5 will use the backend's real
 * OpenAPI export and replace these local types with generated types.
 */
export interface HealthResponse {
  status: "ok";
  api_version: string;
}

export interface SystemInfoResponse {
  app_version: string;
  python: string;
  duckdb: string;
  pyarrow: string;
  api_version: string;
  limits: {
    max_upload_bytes: number;
    max_rows_page: number;
    sniff_sample_rows: number;
  };
  import_roots: Array<{
    id: string;
    label: string;
  }>;
  llm_mode: "off";
}
