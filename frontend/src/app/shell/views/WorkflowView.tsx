import type { UseQueryResult } from "@tanstack/react-query";
import type { ProjectOut } from "../../../api/contracts";
import { ApiProblemError, getApiErrorMessage } from "../../../api/errors";
import { useProjectWorkflow } from "../../../features/projects/hooks";
import { EmptyState } from "../../../components/EmptyState";
import { ErrorPanel } from "../../../components/ErrorPanel";
import { QueryBoundary } from "../../../components/QueryBoundary";
import { WorkflowStepper } from "../../WorkflowStepper";
import { useActiveSessionId } from "../useActiveSessionId";

export function WorkflowView({ projectQuery }: { projectQuery: UseQueryResult<ProjectOut, Error> }) {
  const activeSessionId = useActiveSessionId();
  const workflow = useProjectWorkflow(activeSessionId, projectQuery.isSuccess && Boolean(projectQuery.data));

  if (!activeSessionId) {
    return (
      <section aria-labelledby="workflow-view-title" className="sidebar-view">
        <h2 id="workflow-view-title">Workflow</h2>
        <EmptyState title="Select a session" description="Choose a session to view its workflow." />
      </section>
    );
  }

  if (projectQuery.isPending) {
    return (
      <section aria-labelledby="workflow-view-title" className="sidebar-view">
        <h2 id="workflow-view-title">Workflow</h2>
        <p className="query-loading" role="status">Loading Project...</p>
      </section>
    );
  }

  if (projectQuery.isError) {
    if (projectQuery.error instanceof ApiProblemError && projectQuery.error.code === "PROJECT_NOT_FOUND") {
      return (
        <section aria-labelledby="workflow-view-title" className="sidebar-view">
          <h2 id="workflow-view-title">Workflow</h2>
          <EmptyState title="Project not found" description="The requested Project is unavailable." />
        </section>
      );
    }

    return (
      <section aria-labelledby="workflow-view-title" className="sidebar-view">
        <h2 id="workflow-view-title">Workflow</h2>
        <ErrorPanel title="Project unavailable" message={getApiErrorMessage(projectQuery.error)} />
      </section>
    );
  }

  if (!projectQuery.data) {
    return (
      <section aria-labelledby="workflow-view-title" className="sidebar-view">
        <h2 id="workflow-view-title">Workflow</h2>
        <EmptyState title="Select a session" description="Choose an existing session to view its workflow." />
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
