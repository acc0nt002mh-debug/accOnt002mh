import type { WorkflowOut } from "../../api/contracts";

type WorkflowStage = WorkflowOut["stages"][number]["stage"];

const stageLabels: Record<WorkflowStage, string> = {
  intake: "Intake",
  canonical: "Canonical data",
  explore: "Explore",
  profile: "Profile",
  quality: "Quality",
  cleaning_proposal: "Cleaning proposal",
};

export function getWorkflowStageLabel(stage: WorkflowStage): string {
  return stageLabels[stage];
}
