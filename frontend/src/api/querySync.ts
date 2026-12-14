import type { QueryClient } from "@tanstack/react-query";
import type { JobOut } from "./contracts";
import { queryKeys } from "./queryKeys";

export async function syncProjectSourceSnapshot(
  queryClient: QueryClient,
  projectId: string,
): Promise<void> {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: queryKeys.projectSources(projectId) }),
    queryClient.invalidateQueries({ queryKey: queryKeys.project(projectId), exact: true }),
    queryClient.invalidateQueries({ queryKey: queryKeys.projectWorkflow(projectId) }),
    queryClient.invalidateQueries({ queryKey: queryKeys.projects("active") }),
  ]);
}

export async function syncProjectJobList(queryClient: QueryClient, projectId: string): Promise<void> {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: queryKeys.projectJobs(projectId) }),
    queryClient.invalidateQueries({ queryKey: queryKeys.projectWorkflow(projectId) }),
  ]);
}

/** Refresh only the Project views affected by a terminal Job transition. */
export async function syncTerminalJob(
  queryClient: QueryClient,
  projectId: string,
  job: Pick<JobOut, "kind" | "state" | "result">,
): Promise<void> {
  const invalidations = [
    queryClient.invalidateQueries({ queryKey: queryKeys.projectJobs(projectId) }),
  ];

  if (job.kind === "source_upload") {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: queryKeys.projectSources(projectId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.project(projectId), exact: true }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projectWorkflow(projectId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projects("active") }),
    );
  } else if (job.kind === "source_conversion") {
    invalidations.push(queryClient.invalidateQueries({ queryKey: queryKeys.projectWorkflow(projectId) }));
    if (job.state === "succeeded") {
      invalidations.push(
        queryClient.invalidateQueries({ queryKey: queryKeys.projectSources(projectId) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.project(projectId), exact: true }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectDatasetData(projectId) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectDatasets(projectId) }),
      );
      const datasetId = job.result?.dataset_id;
      const versionId = job.result?.dataset_version_id;
      if (typeof datasetId === "string" && typeof versionId === "string") {
        invalidations.push(
          queryClient.invalidateQueries({
            queryKey: queryKeys.projectDataset(projectId, datasetId),
          }),
          queryClient.invalidateQueries({
            queryKey: queryKeys.datasetVersions(projectId, datasetId),
          }),
          queryClient.invalidateQueries({
            queryKey: queryKeys.datasetVersion(projectId, datasetId, versionId),
          }),
        );
      }
    }
  } else if (job.kind === "source_profile" && job.state === "succeeded") {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: queryKeys.projectDatasetData(projectId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projectDatasets(projectId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projectWorkflow(projectId) }),
    );
  }

  await Promise.all(invalidations);
}
