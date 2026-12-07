import { Link } from "react-router";
import type { WorkflowOut } from "../api/contracts";
import { getWorkflowStageLabel } from "../features/projects/workflowStageLabels";

export function WorkflowStepper({ workflow }: { workflow: WorkflowOut }) {
  return (
    <ol aria-label="Project workflow stages" className="workflow-stepper">
      {workflow.stages.map((stage) => (
        <li className="workflow-step" key={stage.stage}>
          {stage.stage === "intake" && stage.next_action?.route ? (
            <Link className="workflow-step__name workflow-step__link" to={stage.next_action.route}>
              {getWorkflowStageLabel(stage.stage)}
            </Link>
          ) : (
            <span className="workflow-step__name">{getWorkflowStageLabel(stage.stage)}</span>
          )}
          <span className="workflow-step__status">{stage.status.replaceAll("_", " ")}</span>
        </li>
      ))}
    </ol>
  );
}
