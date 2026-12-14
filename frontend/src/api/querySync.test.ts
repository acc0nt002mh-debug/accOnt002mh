import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { PROJECT_ALPHA_ID } from "../test/factories";
import { queryKeys } from "./queryKeys";
import { syncProjectJobList, syncTerminalJob } from "./querySync";

function queryClientWithInvalidationSpy() {
  const client = new QueryClient();
  const invalidate = vi.spyOn(client, "invalidateQueries").mockResolvedValue(undefined);
  return { client, invalidate };
}

describe("terminal Job query synchronization", () => {
  it("refreshes Project source summaries after source assembly reaches a terminal state", async () => {
    const { client, invalidate } = queryClientWithInvalidationSpy();
    await syncTerminalJob(client, PROJECT_ALPHA_ID, {
      kind: "source_upload",
      state: "succeeded",
      result: { source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW" },
    });

    const keys = invalidate.mock.calls.map(([filters]) => filters?.queryKey);
    expect(keys).toContainEqual(queryKeys.projectJobs(PROJECT_ALPHA_ID));
    expect(keys).toContainEqual(queryKeys.projectSources(PROJECT_ALPHA_ID));
    expect(keys).toContainEqual(queryKeys.project(PROJECT_ALPHA_ID));
    expect(keys).toContainEqual(queryKeys.projectWorkflow(PROJECT_ALPHA_ID));
  });

  it("refreshes Dataset and Version views only after successful conversion publication", async () => {
    const { client, invalidate } = queryClientWithInvalidationSpy();
    const datasetId = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
    const versionId = "01ARZ3NDEKTSV4RRFFQ69G5FAX";
    await syncTerminalJob(client, PROJECT_ALPHA_ID, {
      kind: "source_conversion",
      state: "succeeded",
      result: { dataset_id: datasetId, dataset_version_id: versionId },
    });

    const keys = invalidate.mock.calls.map(([filters]) => filters?.queryKey);
    expect(keys).toContainEqual(queryKeys.projectDatasetData(PROJECT_ALPHA_ID));
    expect(keys).toContainEqual(queryKeys.projectDatasets(PROJECT_ALPHA_ID));
    expect(keys).toContainEqual(queryKeys.projectDataset(PROJECT_ALPHA_ID, datasetId));
    expect(keys).toContainEqual(queryKeys.datasetVersions(PROJECT_ALPHA_ID, datasetId));
    expect(keys).toContainEqual(queryKeys.datasetVersion(PROJECT_ALPHA_ID, datasetId, versionId));
    expect(keys).toContainEqual(queryKeys.projectWorkflow(PROJECT_ALPHA_ID));
  });

  it("refreshes Workflow after a failed conversion without refreshing Dataset views", async () => {
    const { client, invalidate } = queryClientWithInvalidationSpy();
    await syncTerminalJob(client, PROJECT_ALPHA_ID, {
      kind: "source_conversion",
      state: "failed",
      result: null,
    });

    const keys = invalidate.mock.calls.map(([filters]) => filters?.queryKey);
    expect(keys).toContainEqual(queryKeys.projectJobs(PROJECT_ALPHA_ID));
    expect(keys).toContainEqual(queryKeys.projectWorkflow(PROJECT_ALPHA_ID));
    expect(keys).not.toContainEqual(queryKeys.projectDatasetData(PROJECT_ALPHA_ID));
    expect(keys).not.toContainEqual(queryKeys.projectSources(PROJECT_ALPHA_ID));
  });

  it("refreshes Workflow after a cancelled conversion", async () => {
    const { client, invalidate } = queryClientWithInvalidationSpy();
    await syncTerminalJob(client, PROJECT_ALPHA_ID, {
      kind: "source_conversion",
      state: "cancelled",
      result: null,
    });

    const keys = invalidate.mock.calls.map(([filters]) => filters?.queryKey);
    expect(keys).toContainEqual(queryKeys.projectJobs(PROJECT_ALPHA_ID));
    expect(keys).toContainEqual(queryKeys.projectWorkflow(PROJECT_ALPHA_ID));
    expect(keys).not.toContainEqual(queryKeys.projectDatasetData(PROJECT_ALPHA_ID));
  });

  it("refreshes Workflow when a Job list transition includes cancellation pending", async () => {
    const { client, invalidate } = queryClientWithInvalidationSpy();
    await syncProjectJobList(client, PROJECT_ALPHA_ID);

    const keys = invalidate.mock.calls.map(([filters]) => filters?.queryKey);
    expect(keys).toContainEqual(queryKeys.projectJobs(PROJECT_ALPHA_ID));
    expect(keys).toContainEqual(queryKeys.projectWorkflow(PROJECT_ALPHA_ID));
  });
});
