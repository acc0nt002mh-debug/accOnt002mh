export const queryKeys = {
  systemHealth: ["system", "health"] as const,
  systemInfo: ["system", "info"] as const,
  projectLists: ["projects"] as const,
  projects: (status: "active" | "archived", cursor?: string) =>
    cursor === undefined ? (["projects", status] as const) : (["projects", status, cursor] as const),
  project: (pid: string) => ["project", pid] as const,
  projectWorkflow: (pid: string) => ["project", pid, "workflow"] as const,
  projectDatasetData: (pid: string) => ["project", pid, "dataset"] as const,
  projectDatasets: (pid: string) => ["project", pid, "datasets"] as const,
  projectDataset: (pid: string, did: string) => ["project", pid, "dataset", did] as const,
  datasetVersions: (pid: string, did: string) => ["project", pid, "dataset", did, "versions"] as const,
  projectSources: (pid: string, cursor?: string) =>
    cursor === undefined
      ? (["project", pid, "sources"] as const)
      : (["project", pid, "sources", cursor] as const),
  projectSource: (pid: string, sid: string) => ["project", pid, "source", sid] as const,
  projectJobs: (pid: string) => ["project", pid, "jobs"] as const,
  projectUploadSession: (pid: string, uid: string) => ["project", pid, "upload-session", uid] as const,
  datasetVersion: (pid: string, did: string, vid: string) =>
    ["project", pid, "dataset", did, "version", vid] as const,
  datasetVersionWorkflow: (pid: string, did: string, vid: string) =>
    ["project", pid, "dataset", did, "version", vid, "workflow"] as const,
  deletionOperation: (pid: string, operationId: string) =>
    ["project", pid, "deletion-operation", operationId] as const,
  deletionOperationForVersion: (pid: string, did: string, vid: string) =>
    ["project", pid, "dataset", did, "version", vid, "deletion-operation"] as const,
  deletionOperationEvents: (pid: string, operationId: string, afterEventId: number) =>
    ["project", pid, "deletion-operation", operationId, "events", afterEventId] as const,
};
