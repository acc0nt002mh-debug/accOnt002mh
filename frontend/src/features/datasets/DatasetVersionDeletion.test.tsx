import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/providers";
import { createAppQueryClient } from "../../app/queryClient";
import { queryKeys } from "../../api/queryKeys";
import { DatasetVersionDeletion } from "./DatasetVersionDeletion";

const projectId = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
const datasetId = "01ARZ3NDEKTSV4RRFFQ69G5FAW";
const versionId = "01ARZ3NDEKTSV4RRFFQ69G5FAX";
const previewId = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
const otherProjectId = "01ARZ3NDEKTSV4RRFFQ69G5FAZ";
const previewPath = `/api/v1/projects/${projectId}/datasets/${datasetId}/versions/${versionId}/deletion-preview`;
const confirmPath = `/api/v1/projects/${projectId}/deletion-operations/${previewId}/confirm`;
const operationPath = `/api/v1/projects/${projectId}/deletion-operations/${previewId}`;
const targetOperationPath = `/api/v1/projects/${projectId}/datasets/${datasetId}/versions/${versionId}/deletion-operation`;
const retryPath = `${operationPath}/retry`;

const impact = {
  jobs: 1,
  job_events: 6,
  profiles: 1,
  contexts: 1,
  artifacts: 2,
  owned_files: 2,
  estimated_bytes: 4096,
  shared_artifacts_preserved: 1,
  shared_files_preserved: 1,
};

const preview = {
  preview_id: previewId,
  target_type: "dataset_version" as const,
  project_id: projectId,
  dataset_id: datasetId,
  dataset_name: "Synthetic Dataset",
  version_id: versionId,
  version_number: 3,
  impact_digest: "a".repeat(64),
  expires_at: "2026-12-14T12:15:00Z",
  impact,
};

function operation(state: "protecting" | "cleanup_failed" | "cleanup_pending" | "completed") {
  return {
    operation_id: previewId,
    target_type: "dataset_version" as const,
    state,
    stage: state === "completed" ? "complete" as const : state === "protecting" ? "protecting" as const : "cleaning_files" as const,
    impact,
    files_pending: state === "completed" ? 0 : 2,
    files_cleaned: state === "completed" ? 2 : 0,
    files_preserved: 1,
    failure_code: state === "cleanup_failed" ? "FILE_CLEANUP_RETRYABLE" : null,
    retry_count: state === "cleanup_failed" ? 1 : 0,
    last_event_id: 4,
    status_url: `/api/v1/projects/${projectId}/deletion-operations/${previewId}`,
    events_url: `/api/v1/projects/${projectId}/deletion-operations/${previewId}/events`,
  };
}

function response(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" },
  });
}

const notFound = {
  type: "urn:xadb:error:DELETION_OPERATION_NOT_FOUND",
  title: "Not found",
  status: 404,
  code: "DELETION_OPERATION_NOT_FOUND",
  detail: "The deletion operation was not found.",
  instance: targetOperationPath,
  request_id: "01ARZ3NDEKTSV4RRFFQ69G5FB1",
  retryable: false,
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DatasetVersionDeletion", () => {
  it("reviews impact, requires explicit intent, reports retryable cleanup, and navigates only after completion", async () => {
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
    let currentOperation = operation("cleanup_failed");
    let retryQueued = false;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url, "http://localhost");
      const method = init?.method ?? "GET";
      if (url.pathname === previewPath && method === "POST") return response(preview);
      if (url.pathname === confirmPath && method === "POST") return response(currentOperation, 202);
      if (url.pathname === targetOperationPath && method === "GET") {
        if (retryQueued) currentOperation = operation("completed");
        return response(retryQueued ? currentOperation : notFound, retryQueued ? 200 : 404);
      }
      if (url.pathname === retryPath && method === "POST") {
        currentOperation = operation("cleanup_pending");
        retryQueued = true;
        return response(currentOperation, 202);
      }
      throw new TypeError(`Unexpected synthetic test route: ${method} ${url.pathname}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createAppQueryClient();
    queryClient.setQueryData(queryKeys.projectDataset(projectId, datasetId), { id: datasetId });
    queryClient.setQueryData(queryKeys.projectDatasets(projectId), []);
    queryClient.setQueryData(queryKeys.project(projectId), { id: projectId });
    queryClient.setQueryData(queryKeys.projectWorkflow(projectId), { status: "ready" });
    queryClient.setQueryData(queryKeys.projectSources(projectId), { items: [] });
    queryClient.setQueryData(queryKeys.projectJobs(projectId), { items: [] });
    queryClient.setQueryData(queryKeys.projectDataset(otherProjectId, datasetId), { id: datasetId });

    const router = createMemoryRouter(
      [
        {
          path: "/p/:pid/datasets/:did/versions/:vid",
          element: <DatasetVersionDeletion projectId={projectId} datasetId={datasetId} versionId={versionId} versionNumber={3} />,
        },
        { path: "/p/:pid/datasets/:did", element: <h1>Dataset history destination</h1> },
      ],
      { initialEntries: [`/p/${projectId}/datasets/${datasetId}/versions/${versionId}`] },
    );

    render(
      <AppProviders client={queryClient}>
        <RouterProvider router={router} />
      </AppProviders>,
    );

    await user.click(await screen.findByRole("button", { name: "Delete Version 3" }));
    expect(await screen.findByText("Synthetic Dataset")).toBeInTheDocument();
    expect(screen.getByText("6", { selector: "dd" })).toBeInTheDocument();
    expect(screen.getByText("Shared artifacts preserved").parentElement).toHaveTextContent("1");
    expect(screen.getByText(/The Source, Dataset, and other Versions remain\./)).toBeInTheDocument();
    expect(screen.queryByText(/stored_rel_path|C:\\\\Users|harddrive\.csv/i)).not.toBeInTheDocument();

    const confirmButton = screen.getByRole("button", { name: "Permanently delete Version" });
    expect(confirmButton).toBeDisabled();
    await user.click(screen.getByRole("checkbox"));
    expect(confirmButton).toBeEnabled();
    await user.click(confirmButton);

    expect(await screen.findByRole("heading", { name: "Version removed" })).toBeInTheDocument();
    expect(screen.getByText("Dataset Version records were removed, but file cleanup needs a retry.")).toBeInTheDocument();
    expect(screen.getByText("Files remaining").parentElement).toHaveTextContent("2");
    expect(screen.queryByRole("button", { name: "Delete Version 3" })).not.toBeInTheDocument();
    expect(screen.queryByText("Dataset history destination")).not.toBeInTheDocument();
    expect(queryClient.getQueryState(queryKeys.projectDataset(otherProjectId, datasetId))?.isInvalidated).toBeFalsy();
    expect(queryClient.getQueryState(queryKeys.projectDataset(projectId, datasetId))?.isInvalidated).toBe(true);

    await user.click(screen.getByRole("button", { name: "Retry file cleanup" }));
    await waitFor(() => expect(screen.getByText("Dataset Version deletion and eligible artifact cleanup are complete.")).toBeInTheDocument());
    expect(navigateAfterCompletion).toBeDefined();
    await act(async () => navigateAfterCompletion?.());
    expect(screen.getByRole("heading", { name: "Dataset history destination" })).toBeInTheDocument();
    expect(queryClient.getQueryState(queryKeys.datasetVersion(projectId, datasetId, versionId))).toBeUndefined();
    expect(fetchMock).toHaveBeenCalledWith(previewPath, expect.objectContaining({ method: "POST" }));
    const confirmCall = fetchMock.mock.calls.find(([input, init]) => String(input).includes("/confirm") && init?.method === "POST");
    expect(JSON.parse(String(confirmCall?.[1]?.body))).toEqual({
      preview_id: previewId,
      impact_digest: "a".repeat(64),
      explicit_confirmation: true,
    });
    expect(fetchMock).toHaveBeenCalledWith(retryPath, expect.objectContaining({ method: "POST" }));
  });
});
