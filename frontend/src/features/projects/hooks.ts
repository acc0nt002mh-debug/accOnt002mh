import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createProject,
  getProject,
  getProjectWorkflow,
  listProjects,
  patchProject,
} from "../../api/client";
import type {
  ProjectCreate,
  ProjectListQuery,
  ProjectStatus,
} from "../../api/contracts";
import { queryKeys } from "../../api/queryKeys";

export function useProjects(status: ProjectStatus, cursor?: string) {
  const query: ProjectListQuery = { status, limit: 50, ...(cursor ? { cursor } : {}) };
  return useQuery({
    queryKey: queryKeys.projects(status, cursor),
    queryFn: ({ signal }) => listProjects(query, signal),
  });
}

export function useProject(pid: string | undefined) {
  return useQuery({
    queryKey: queryKeys.project(pid ?? ""),
    queryFn: ({ signal }) => {
      if (!pid) throw new Error("A Project ID is required.");
      return getProject(pid, signal);
    },
    enabled: Boolean(pid),
  });
}

export function useProjectWorkflow(pid: string | undefined, enabled = Boolean(pid)) {
  return useQuery({
    queryKey: queryKeys.projectWorkflow(pid ?? ""),
    queryFn: ({ signal }) => {
      if (!pid) throw new Error("A Project ID is required.");
      return getProjectWorkflow(pid, signal);
    },
    enabled: Boolean(pid) && enabled,
  });
}

export function useCreateProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ command, idempotencyKey }: { command: ProjectCreate; idempotencyKey: string }) =>
      createProject(command, idempotencyKey),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.projects("active") });
    },
  });
}

function useProjectStatusMutation(status: ProjectStatus) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ pid }: { pid: string }) => patchProject(pid, { status }),
    onSuccess: async (project) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.projectLists }),
        queryClient.invalidateQueries({ queryKey: queryKeys.project(project.id), exact: true }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectWorkflow(project.id) }),
      ]);
    },
  });
}

export function useArchiveProject() {
  return useProjectStatusMutation("archived");
}

export function useRestoreProject() {
  return useProjectStatusMutation("active");
}
