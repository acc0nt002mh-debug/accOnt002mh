export type ActivityId = "sessions" | "workflow";

export interface ActivityDefinition {
  id: ActivityId;
  label: string;
  requiresSession: boolean;
  icon: "sessions" | "workflow";
}

export const activities: ActivityDefinition[] = [
  { id: "sessions", label: "Sessions", requiresSession: false, icon: "sessions" },
  { id: "workflow", label: "Workflow", requiresSession: true, icon: "workflow" },
];

export function isActivityId(value: unknown): value is ActivityId {
  return value === "sessions" || value === "workflow";
}
