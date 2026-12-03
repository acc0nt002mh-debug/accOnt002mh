import type { WorkflowOut } from "../api/contracts";
import { getWorkflowStageLabel } from "../features/projects/workflowStageLabels";

export function WorkflowStepper({ workflow }: { workflow: WorkflowOut }) {
  return (
    <ol aria-label="Project workflow stages" className="workflow-stepper">
      {workflow.stages.map((stage) => (
        <li className="workflow-step" key={stage.stage}>
          <span className="workflow-step__name">{getWorkflowStageLabel(stage.stage)}</span>
          <span className="workflow-step__status">{stage.status.replaceAll("_", " ")}</span>
        </li>
      ))}
    </ol>
  );
}
