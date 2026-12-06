import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  importProjectSourcePath,
  listProjectSources,
} from "../../api/client";
import type { ImportPathIn, SourceListQuery } from "../../api/contracts";
import { queryKeys } from "../../api/queryKeys";
import { uploadSourceWithProgress, type UploadOptions } from "./uploadXhr";

export function useProjectSources(
  pid: string | undefined,
  cursor?: string,
  enabled = Boolean(pid),
) {
  const query: SourceListQuery = { limit: 50, ...(cursor ? { cursor } : {}) };
  return useQuery({
    queryKey: queryKeys.projectSources(pid ?? "", cursor),
    queryFn: () => {
      if (!pid) throw new Error("A Project ID is required.");
      return listProjectSources(pid, query);
    },
    enabled: Boolean(pid) && enabled,
  });
}

function useInvalidateSourceData(pid: string) {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.projectSources(pid) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.project(pid), exact: true }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projectWorkflow(pid) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projects("active") }),
    ]);
  };
}

export function useUploadProjectSource(pid: string) {
  const invalidate = useInvalidateSourceData(pid);
  return useMutation({
    mutationFn: ({ file, ...options }: { file: File } & UploadOptions) =>
      uploadSourceWithProgress(pid, file, options),
    onSuccess: () => {
      void invalidate().catch(() => undefined);
    },
  });
}

export function useImportProjectSourcePath(pid: string) {
  const invalidate = useInvalidateSourceData(pid);
  return useMutation({
    mutationFn: ({
      command,
      idempotencyKey,
    }: {
      command: ImportPathIn;
      idempotencyKey: string;
    }) => importProjectSourcePath(pid, command, idempotencyKey),
    onSuccess: () => {
      void invalidate().catch(() => undefined);
    },
  });
}
