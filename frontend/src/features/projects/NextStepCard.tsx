import type { WorkflowOut } from "../../api/contracts";
import { getWorkflowStageLabel } from "./workflowStageLabels";

export function NextStepCard({ workflow }: { workflow: WorkflowOut }) {
  const nextStage = workflow.next_stage;
  return (
    <section aria-labelledby="next-step-title" className="next-step-card">
      <h2 id="next-step-title">Next step</h2>
      <p>{nextStage ? getWorkflowStageLabel(nextStage) : "All planned stages are complete."}</p>
    </section>
  );
}
