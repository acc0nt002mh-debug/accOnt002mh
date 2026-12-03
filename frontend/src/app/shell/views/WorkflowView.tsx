import { useProjectWorkflow } from "../../../features/projects/hooks";
import { EmptyState } from "../../../components/EmptyState";
import { QueryBoundary } from "../../../components/QueryBoundary";
import { WorkflowStepper } from "../../WorkflowStepper";
import { useActiveSessionId } from "../useActiveSessionId";

export function WorkflowView() {
  const activeSessionId = useActiveSessionId();
  const workflow = useProjectWorkflow(activeSessionId);

  if (!activeSessionId) {
    return (
      <section aria-labelledby="workflow-view-title" className="sidebar-view">
        <h2 id="workflow-view-title">Workflow</h2>
        <EmptyState title="Select a session" description="Choose a session to view its workflow." />
      </section>
    );
  }

  return (
    <section aria-labelledby="workflow-view-title" className="sidebar-view">
      <h2 id="workflow-view-title">Workflow</h2>
      <QueryBoundary query={workflow} loadingLabel="Loading workflow..." errorTitle="Workflow unavailable">
        {(data) => <WorkflowStepper workflow={data} />}
      </QueryBoundary>
    </section>
  );
}
