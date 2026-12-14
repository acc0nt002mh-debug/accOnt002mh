import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AnalysisPlan, DatasetVersionDetail, DatasetVersionWorkflow, DeletionOperation } from "../../api/contracts";
import { queryKeys } from "../../api/queryKeys";
import { AppProviders } from "../../app/providers";
import { createAppQueryClient } from "../../app/queryClient";
import { createMockFetch } from "../../test/mockFetch";
import { DatasetVersionPage } from "./DatasetVersionPage";

const projectId = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
const datasetId = "01ARZ3NDEKTSV4RRFFQ69G5FAW";
const versionId = "01ARZ3NDEKTSV4RRFFQ69G5FAX";
const workflowPath = `/api/v1/projects/${projectId}/datasets/${datasetId}/versions/${versionId}/workflow`;
const detailPath = `/api/v1/projects/${projectId}/datasets/${datasetId}/versions/${versionId}`;
const deletionLookupPath = `/api/v1/projects/${projectId}/datasets/${datasetId}/versions/${versionId}/deletion-operation`;
const deletionPreviewPath = `/api/v1/projects/${projectId}/datasets/${datasetId}/versions/${versionId}/deletion-preview`;
const deletionOperationId = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
const deletionConfirmPath = `/api/v1/projects/${projectId}/deletion-operations/${deletionOperationId}/confirm`;
const deletionRetryPath = `/api/v1/projects/${projectId}/deletion-operations/${deletionOperationId}/retry`;
const deletionNotFound = {
  type: "urn:xadb:error:DELETION_OPERATION_NOT_FOUND",
  title: "Not found",
  status: 404,
  code: "DELETION_OPERATION_NOT_FOUND",
  detail: "The deletion operation was not found.",
  instance: deletionLookupPath,
  request_id: "01ARZ3NDEKTSV4RRFFQ69G5FB1",
  retryable: false,
};

const detail: DatasetVersionDetail = {
  version: {
    id: versionId,
    project_id: projectId,
    dataset_id: datasetId,
    source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAY",
    version_number: 1,
    row_count: 2,
    column_count: 2,
    source_sha256: "a".repeat(64),
    raw_text_artifact_id: "01ARZ3NDEKTSV4RRFFQ69G5FAZ",
    parquet_artifact_id: "01ARZ3NDEKTSV4RRFFQ69G5FB0",
    parquet_sha256: "b".repeat(64),
    parquet_size_bytes: 2048,
    schema: [
      {
        position: 0,
        column_id: "column_000001",
        name: "record_id",
        logical_type: "VARCHAR",
        null_count: 0,
        empty_string_count: 0,
        type_conflict_count: 0,
        inference: "identifier_preserved",
      },
      {
        position: 1,
        column_id: "column_000002",
        name: "amount",
        logical_type: "BIGINT",
        null_count: 1,
        empty_string_count: 0,
        type_conflict_count: 0,
        inference: "full_data_census",
      },
    ],
    conversion_manifest: { schema_policy: "raw_text_then_full_data_census_v1" },
    created_at: "2026-12-10T00:00:00Z",
  },
  profile: { row_count: 2, exactness: "exact" },
};

const versionWorkflow: DatasetVersionWorkflow = {
  project_id: projectId,
  dataset_id: datasetId,
  version_id: versionId,
  version_number: 1,
  nodes: [],
  next_action: null,
};

const deletionImpact = {
  jobs: 1,
  job_events: 4,
  profiles: 1,
  contexts: 1,
  artifacts: 2,
  owned_files: 2,
  estimated_bytes: 1024,
  shared_artifacts_preserved: 0,
  shared_files_preserved: 0,
};

function deletionOperation(
  state: "protecting" | "cleanup_pending" | "cleanup_failed" | "completed",
): DeletionOperation {
  return {
    operation_id: deletionOperationId,
    target_type: "dataset_version",
    state,
    stage: state === "protecting" ? "protecting" : state === "completed" ? "complete" : "cleaning_files",
    impact: deletionImpact,
    files_pending: state === "completed" ? 0 : 2,
    files_cleaned: state === "completed" ? 2 : 0,
    files_preserved: 0,
    failure_code: state === "cleanup_failed" ? "FILE_CLEANUP_RETRYABLE" : null,
    retry_count: state === "cleanup_failed" ? 1 : 0,
    last_event_id: 3,
    status_url: `/api/v1/projects/${projectId}/deletion-operations/${deletionOperationId}`,
    events_url: `/api/v1/projects/${projectId}/deletion-operations/${deletionOperationId}/events`,
  };
}

const notFoundVersion = {
  type: "urn:xadb:error:DATASET_VERSION_NOT_FOUND",
  title: "Not found",
  status: 404,
  code: "DATASET_VERSION_NOT_FOUND",
  detail: "The Dataset Version was not found in this Project and Dataset.",
  instance: detailPath,
  request_id: "01ARZ3NDEKTSV4RRFFQ69G5FB1",
  retryable: false,
};

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("DatasetVersionPage", () => {
  it("renders the verified Dataset Version metadata from the Project-scoped API", async () => {
    const path = `/api/v1/projects/${projectId}/datasets/${datasetId}/versions/${versionId}`;
    const fetchMock = createMockFetch({
      ["GET " + path]: { body: detail },
      ["GET " + workflowPath]: { body: versionWorkflow },
      ["GET " + deletionLookupPath]: { body: deletionNotFound, status: 404, headers: { "content-type": "application/problem+json" } },
    });
    vi.stubGlobal("fetch", fetchMock);
    const router = createMemoryRouter(
      [{ path: "/p/:pid/datasets/:did/versions/:vid", element: <DatasetVersionPage /> }],
      { initialEntries: [`/p/${projectId}/datasets/${datasetId}/versions/${versionId}`] },
    );

    render(
      <AppProviders client={createAppQueryClient()}>
        <RouterProvider router={router} />
      </AppProviders>,
    );

    expect(await screen.findByRole("heading", { name: "Dataset Version 1" })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /record_id/ })).toHaveTextContent("VARCHAR");
    expect(screen.getByRole("row", { name: /amount/ })).toHaveTextContent("1");
    expect(screen.getByText(/Computed locally by deterministic DuckDB\/PyArrow scans/)).toBeInTheDocument();
    expect(await screen.findByText("No workflow status is available for this Version.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(path, expect.objectContaining({ method: "GET" }));
    expect(fetchMock).toHaveBeenCalledWith(workflowPath, expect.objectContaining({ method: "GET" }));
  });

  it("creates a local planning-only proposal without exposing raw dataset values", async () => {
    const path = `/api/v1/projects/${projectId}/datasets/${datasetId}/versions/${versionId}`;
    const planPath = `${path}/plans`;
    const plan: AnalysisPlan = {
      plan_schema_version: 1,
      project_id: projectId,
      dataset_id: datasetId,
      dataset_version_id: versionId,
      user_intent: "Summarize numeric measures",
      tasks: [{
        task_id: "intent_summary",
        title: "Propose a bounded intent summary",
        required_columns: ["column_000002"],
        dependencies: ["quality_review"],
        required_tools: [{
          tool_id: "duckdb.read_only_aggregate",
          availability: "proposal_only_not_executed",
          purpose: "Future local tool proposal",
        }],
        estimated_resources: {
          memory_budget_bytes: 268435456,
          full_dataset_scan_expected: true,
          bounded_output_rows: 1000,
        },
        expected_outputs: ["bounded aggregate summary"],
        data_quality_prerequisites: ["review null percentages"],
      }],
      uncertainties: [],
      safety_considerations: ["No query or data change is executed."],
      privacy: {
        provider: "deterministic_local",
        raw_rows_included: false,
        raw_values_included: false,
        filesystem_paths_included: false,
        remote_provider_used: false,
        remote_consent_required_before_any_remote_use: true,
      },
      execution_status: "not_executed",
      user_approval_required: true,
    };
    const fetchMock = createMockFetch({
      ["GET " + path]: { body: detail },
      ["GET " + workflowPath]: { body: versionWorkflow },
      ["GET " + deletionLookupPath]: { body: deletionNotFound, status: 404, headers: { "content-type": "application/problem+json" } },
      ["POST " + planPath]: { body: plan },
    });
    vi.stubGlobal("fetch", fetchMock);
    const router = createMemoryRouter(
      [{ path: "/p/:pid/datasets/:did/versions/:vid", element: <DatasetVersionPage /> }],
      { initialEntries: [`/p/${projectId}/datasets/${datasetId}/versions/${versionId}`] },
    );
    render(<AppProviders client={createAppQueryClient()}><RouterProvider router={router} /></AppProviders>);

    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Analysis intent"), plan.user_intent);
    await user.click(screen.getByRole("button", { name: "Prepare plan" }));

    expect(await screen.findByRole("region", { name: "Proposed analysis plan" })).toBeInTheDocument();
    expect(screen.getByText(/remote provider used: no; data queries executed: no/)).toBeInTheDocument();
    expect(screen.getByText(/Column references: column_000002/)).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(planPath, expect.objectContaining({ method: "POST" }));
    const request = fetchMock.mock.calls.find(([input]) => String(input).endsWith("/plans"));
    expect(new Headers(request?.[1]?.headers).get("X-XADB-Client")).toBe("web");
    expect(JSON.stringify(plan)).not.toContain("000123");
  });

  it("keeps deletion status mounted after the Version transitions to logical removal", async () => {
    const user = userEvent.setup();
    let operationReads = 0;
    const preview = {
      preview_id: deletionOperationId,
      target_type: "dataset_version" as const,
      project_id: projectId,
      dataset_id: datasetId,
      dataset_name: "Synthetic Dataset",
      version_id: versionId,
      version_number: 1,
      impact_digest: "c".repeat(64),
      expires_at: "2026-12-14T12:15:00Z",
      impact: deletionImpact,
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
      const rawUrl = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const path = new URL(rawUrl, "http://localhost").pathname;
      const method = (init?.method ?? "GET").toUpperCase();
      if (path === detailPath && method === "GET") return new Response(JSON.stringify(detail));
      if (path === workflowPath && method === "GET") return new Response(JSON.stringify(versionWorkflow));
      if (path === deletionLookupPath && method === "GET") {
        operationReads += 1;
        if (operationReads === 1) return new Response(JSON.stringify(deletionNotFound), { status: 404, headers: { "content-type": "application/problem+json" } });
        return new Response(JSON.stringify(deletionOperation("completed")));
      }
      if (path === deletionPreviewPath && method === "POST") return new Response(JSON.stringify(preview));
      if (path === deletionConfirmPath && method === "POST") return new Response(JSON.stringify(deletionOperation("cleanup_pending")), { status: 202 });
      throw new TypeError(`Unexpected synthetic test route: ${method} ${path}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const queryClient = createAppQueryClient();
    const router = createMemoryRouter(
      [
        { path: "/p/:pid/datasets/:did/versions/:vid", element: <DatasetVersionPage /> },
        { path: "/p/:pid/datasets/:did", element: <h1>Dataset history destination</h1> },
      ],
      { initialEntries: [`/p/${projectId}/datasets/${datasetId}/versions/${versionId}`] },
    );
    render(<AppProviders client={queryClient}><RouterProvider router={router} /></AppProviders>);

    expect(await screen.findByRole("heading", { name: "Dataset Version 1" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Delete Version 1" }));
    expect(await screen.findByText("Synthetic Dataset")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: "Permanently delete Version" }));

    expect(await screen.findByRole("heading", { name: "Dataset Version removed" })).toBeInTheDocument();
    expect(screen.getByText("Dataset Version records were removed. Artifact file cleanup is still in progress.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Dataset Version 1" })).not.toBeInTheDocument();
    expect(queryClient.getQueryData(queryKeys.datasetVersion(projectId, datasetId, versionId))).toBeUndefined();
    expect(fetchMock.mock.calls.filter(([input]) => String(input) === detailPath)).toHaveLength(1);
    await waitFor(() => expect(screen.getByText("Dataset Version deletion and eligible artifact cleanup are complete.")).toBeInTheDocument());
    expect(screen.queryByText("Dataset Version unavailable")).not.toBeInTheDocument();
  });

  it.each(["protecting", "cleanup_pending"] as const)(
    "recovers %s status after a fresh page mount",
    async (state) => {
      const detailResponse = state === "protecting"
        ? { body: detail }
        : { body: notFoundVersion, status: 404, headers: { "content-type": "application/problem+json" } };
      const fetchMock = createMockFetch({
        ["GET " + detailPath]: detailResponse,
        ["GET " + workflowPath]: { body: versionWorkflow },
        ["GET " + deletionLookupPath]: { body: deletionOperation(state) },
      });
      vi.stubGlobal("fetch", fetchMock);
      const router = createMemoryRouter(
        [{ path: "/p/:pid/datasets/:did/versions/:vid", element: <DatasetVersionPage /> }],
        { initialEntries: [`/p/${projectId}/datasets/${datasetId}/versions/${versionId}`] },
      );
      render(<AppProviders client={createAppQueryClient()}><RouterProvider router={router} /></AppProviders>);

      if (state === "protecting") {
        expect(await screen.findByText("Waiting for the current conversion writer to stop safely.")).toBeInTheDocument();
        expect(screen.getByRole("heading", { name: "Dataset Version 1" })).toBeInTheDocument();
      } else {
        expect(await screen.findByRole("heading", { name: "Dataset Version removed" })).toBeInTheDocument();
        expect(screen.getByText("Dataset Version records were removed. Artifact file cleanup is still in progress.")).toBeInTheDocument();
        expect(screen.queryByText("Dataset Version unavailable")).not.toBeInTheDocument();
      }
      expect(fetchMock).toHaveBeenCalledWith(deletionLookupPath, expect.objectContaining({ method: "GET" }));
    },
  );

  it("recovers cleanup failure after refresh, retries, and navigates only after completion", async () => {
    const user = userEvent.setup();
    const realSetTimeout = globalThis.setTimeout.bind(globalThis);
    let navigateAfterCompletion: (() => void) | undefined;
    vi.spyOn(window, "setTimeout").mockImplementation((handler, timeout) => {
      if (timeout === 1600 && typeof handler === "function") {
        navigateAfterCompletion = handler;
        return realSetTimeout(() => undefined, 0);
      }
      return realSetTimeout(handler, timeout);
    });
    let operationReads = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
      const rawUrl = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const path = new URL(rawUrl, "http://localhost").pathname;
      const method = (init?.method ?? "GET").toUpperCase();
      if (path === detailPath) return new Response(JSON.stringify(notFoundVersion), { status: 404, headers: { "content-type": "application/problem+json" } });
      if (path === deletionLookupPath) {
        operationReads += 1;
        return new Response(JSON.stringify(deletionOperation(operationReads <= 1 ? "cleanup_failed" : "completed")));
      }
      if (path === deletionRetryPath && method === "POST") return new Response(JSON.stringify(deletionOperation("cleanup_pending")), { status: 202 });
      throw new TypeError(`Unexpected synthetic test route: ${method} ${path}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const queryClient = createAppQueryClient();
    const router = createMemoryRouter(
      [
        { path: "/p/:pid/datasets/:did/versions/:vid", element: <DatasetVersionPage /> },
        { path: "/p/:pid/datasets/:did", element: <h1>Dataset history destination</h1> },
      ],
      { initialEntries: [`/p/${projectId}/datasets/${datasetId}/versions/${versionId}`] },
    );
    render(<AppProviders client={queryClient}><RouterProvider router={router} /></AppProviders>);

    expect(await screen.findByRole("heading", { name: "Dataset Version removed" })).toBeInTheDocument();
    expect(screen.getByText("Dataset Version records were removed, but file cleanup needs a retry.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry file cleanup" }));
    expect(await screen.findByText("Dataset Version deletion and eligible artifact cleanup are complete.")).toBeInTheDocument();
    expect(navigateAfterCompletion).toBeDefined();
    await act(async () => navigateAfterCompletion?.());
    expect(screen.getByRole("heading", { name: "Dataset history destination" })).toBeInTheDocument();
    expect(queryClient.getQueryData(queryKeys.datasetVersion(projectId, datasetId, versionId))).toBeUndefined();
  });
});
