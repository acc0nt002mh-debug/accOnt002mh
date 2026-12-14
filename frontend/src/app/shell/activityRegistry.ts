export type ActivityId = "sessions" | "workflow";

export interface ActivityDefinition {
  id: ActivityId;
  label: string;
  requiresProject: boolean;
  icon: "projects" | "workflow";
}

export const activities: ActivityDefinition[] = [
  { id: "sessions", label: "Projects", requiresProject: false, icon: "projects" },
  { id: "workflow", label: "Workflow", requiresProject: true, icon: "workflow" },
];

export function isActivityId(value: unknown): value is ActivityId {
  return value === "sessions" || value === "workflow";
}
