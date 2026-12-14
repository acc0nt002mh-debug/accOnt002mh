import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  cancelProjectJob,
  cancelProjectUploadSession,
  createSourceConversion,
  createProjectUploadSession,
  finalizeProjectUploadSession,
  getProjectUploadSession,
  importProjectSourcePath,
  listProjectJobs,
  listProjectSources,
  putProjectUploadChunk,
} from "../../api/client";
import type { ConversionCreate, ImportPathIn, SourceListQuery, UploadSessionCreate } from "../../api/contracts";
import { queryKeys } from "../../api/queryKeys";
import { syncProjectJobList, syncProjectSourceSnapshot, syncTerminalJob } from "../../api/querySync";
import { uploadSourceWithProgress, type UploadOptions } from "./uploadXhr";

export function useProjectSources(
  pid: string | undefined,
  cursor?: string,
  enabled = Boolean(pid),
) {
  const query: SourceListQuery = { limit: 50, ...(cursor ? { cursor } : {}) };
  return useQuery({
    queryKey: queryKeys.projectSources(pid ?? "", cursor),
    queryFn: ({ signal }) => {
      if (!pid) throw new Error("A Project ID is required.");
      return listProjectSources(pid, query, signal);
    },
    enabled: Boolean(pid) && enabled,
  });
}

function useInvalidateSourceData(pid: string) {
  const queryClient = useQueryClient();
  return () => syncProjectSourceSnapshot(queryClient, pid);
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

export function useProjectJobs(pid: string | undefined, enabled = Boolean(pid)) {
  return useQuery({
    queryKey: queryKeys.projectJobs(pid ?? ""),
    queryFn: ({ signal }) => {
      if (!pid) throw new Error("A Project ID is required.");
      return listProjectJobs(pid, signal);
    },
    enabled: Boolean(pid) && enabled,
    refetchInterval: (query) =>
      query.state.data?.items.some((job) =>
        ["queued", "running", "cancel_requested"].includes(job.state),
      )
        ? 2500
        : false,
    refetchIntervalInBackground: false,
  });
}

export function useCreateSourceConversion(pid: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      did,
      sid,
      command,
      idempotencyKey,
    }: {
      did: string;
      sid: string;
      command: ConversionCreate;
      idempotencyKey: string;
    }) => createSourceConversion(pid, did, sid, command, idempotencyKey),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.projectJobs(pid) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.project(pid), exact: true }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectWorkflow(pid) }),
      ]);
    },
  });
}

export function useCancelProjectJob(pid: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (jid: string) => cancelProjectJob(pid, jid),
    onSuccess: async (job) => {
      if (["succeeded", "failed", "cancelled"].includes(job.state)) {
        await syncTerminalJob(queryClient, pid, job);
      } else {
        await syncProjectJobList(queryClient, pid);
      }
    },
  });
}

export function useCreateProjectUploadSession(pid: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ command, idempotencyKey }: { command: UploadSessionCreate; idempotencyKey: string }) =>
      createProjectUploadSession(pid, command, idempotencyKey),
    onSuccess: () => {
      void Promise.all([
        syncProjectSourceSnapshot(queryClient, pid),
        syncProjectJobList(queryClient, pid),
      ]).catch(() => undefined);
    },
  });
}

export function useProjectUploadSession(pid: string, uid: string, enabled = Boolean(pid && uid)) {
  return useQuery({
    queryKey: queryKeys.projectUploadSession(pid, uid),
    queryFn: ({ signal }) => getProjectUploadSession(pid, uid, signal),
    enabled: Boolean(pid && uid) && enabled,
  });
}

export function usePutProjectUploadChunk(pid: string) {
  return useMutation({
    mutationFn: ({
      uid,
      index,
      body,
      chunkSha256,
      signal,
    }: {
      uid: string;
      index: number;
      body: ArrayBuffer;
      chunkSha256: string;
      signal?: AbortSignal;
    }) => putProjectUploadChunk(pid, uid, index, body, chunkSha256, signal),
  });
}

export function useFinalizeProjectUploadSession(pid: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (uid: string) => finalizeProjectUploadSession(pid, uid),
    onSuccess: () => {
      void syncProjectJobList(queryClient, pid).catch(() => undefined);
    },
  });
}

export function useCancelProjectUploadSession(pid: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (uid: string) => cancelProjectUploadSession(pid, uid),
    onSuccess: async () => {
      await Promise.all([
        syncProjectSourceSnapshot(queryClient, pid),
        syncProjectJobList(queryClient, pid),
      ]);
    },
  });
}
