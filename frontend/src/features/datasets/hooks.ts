import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createProjectDataset,
  getDatasetVersionWorkflow,
  getProjectDataset,
  listDatasetVersions,
  listProjectDatasets,
} from "../../api/client";
import type { DatasetCreate } from "../../api/contracts";
import { queryKeys } from "../../api/queryKeys";

export function useProjectDatasets(pid: string | undefined, enabled = Boolean(pid)) {
  return useQuery({
    queryKey: queryKeys.projectDatasets(pid ?? ""),
    queryFn: () => {
      if (!pid) throw new Error("A Project ID is required.");
      return listProjectDatasets(pid);
    },
    enabled: Boolean(pid) && enabled,
  });
}

export function useProjectDataset(pid: string | undefined, did: string | undefined) {
  return useQuery({
    queryKey: queryKeys.projectDataset(pid ?? "", did ?? ""),
    queryFn: ({ signal }) => {
      if (!pid || !did) throw new Error("A Project and Dataset ID are required.");
      return getProjectDataset(pid, did, signal);
    },
    enabled: Boolean(pid && did),
  });
}

export function useDatasetVersions(pid: string | undefined, did: string | undefined) {
  return useQuery({
    queryKey: queryKeys.datasetVersions(pid ?? "", did ?? ""),
    queryFn: ({ signal }) => {
      if (!pid || !did) throw new Error("A Project and Dataset ID are required.");
      return listDatasetVersions(pid, did, signal);
    },
    enabled: Boolean(pid && did),
  });
}

export function useDatasetVersionWorkflow(
  pid: string | undefined,
  did: string | undefined,
  vid: string | undefined,
) {
  return useQuery({
    queryKey: queryKeys.datasetVersionWorkflow(pid ?? "", did ?? "", vid ?? ""),
    queryFn: ({ signal }) => {
      if (!pid || !did || !vid) throw new Error("A Project, Dataset, and Version ID are required.");
      return getDatasetVersionWorkflow(pid, did, vid, signal);
    },
    enabled: Boolean(pid && did && vid),
  });
}

export function useCreateProjectDataset(pid: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (command: DatasetCreate) => createProjectDataset(pid, command),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.projectDatasets(pid) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.project(pid), exact: true }),
      ]);
    },
  });
}
