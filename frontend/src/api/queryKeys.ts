export const queryKeys = {
  systemHealth: ["system", "health"] as const,
  systemInfo: ["system", "info"] as const,
  projectLists: ["projects"] as const,
  projects: (status: "active" | "archived", cursor?: string) =>
    cursor === undefined ? (["projects", status] as const) : (["projects", status, cursor] as const),
  project: (pid: string) => ["project", pid] as const,
  projectWorkflow: (pid: string) => ["project", pid, "workflow"] as const,
};
