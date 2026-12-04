import { Link } from "react-router";
import type { WorkflowOut } from "../../api/contracts";
import { getWorkflowStageLabel } from "./workflowStageLabels";

export function NextStepCard({ workflow }: { workflow: WorkflowOut }) {
  const nextStage = workflow.next_stage;
  const nextAction = workflow.stages.find((stage) => stage.stage === nextStage)?.next_action;
  return (
    <section aria-labelledby="next-step-title" className="next-step-card">
      <h2 id="next-step-title">Next step</h2>
      <p>{nextStage ? getWorkflowStageLabel(nextStage) : "All planned stages are complete."}</p>
      {nextAction?.route ? <Link to={nextAction.route}>{nextAction.label}</Link> : null}
    </section>
  );
}
