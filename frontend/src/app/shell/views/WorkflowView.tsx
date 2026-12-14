import type { UseQueryResult } from "@tanstack/react-query";
import type { ProjectOut } from "../../../api/contracts";
import { ApiProblemError, getApiErrorMessage } from "../../../api/errors";
import { useProjectWorkflow } from "../../../features/projects/hooks";
import { EmptyState } from "../../../components/EmptyState";
import { ErrorPanel } from "../../../components/ErrorPanel";
import { QueryBoundary } from "../../../components/QueryBoundary";
import { WorkflowStepper } from "../../WorkflowStepper";
import { useActiveProjectId } from "../useActiveSessionId";

export function WorkflowView({ projectQuery }: { projectQuery: UseQueryResult<ProjectOut, Error> }) {
  const activeProjectId = useActiveProjectId();
  const workflow = useProjectWorkflow(activeProjectId, Boolean(projectQuery.data));

  if (!activeProjectId) {
    return (
      <section aria-labelledby="sidebar-view-title" className="sidebar-view">
        <EmptyState title="Select a Project" description="Choose a Project to view its workflow." />
      </section>
    );
  }

  if (projectQuery.isPending) {
    return (
      <section aria-labelledby="sidebar-view-title" className="sidebar-view">
        <p className="query-loading" role="status">Loading Project...</p>
      </section>
    );
  }

  if (projectQuery.isError && !projectQuery.data) {
    if (projectQuery.error instanceof ApiProblemError && projectQuery.error.code === "PROJECT_NOT_FOUND") {
      return (
        <section aria-labelledby="sidebar-view-title" className="sidebar-view">
          <EmptyState title="Project not found" description="The requested Project is unavailable." />
        </section>
      );
    }

    return (
      <section aria-labelledby="sidebar-view-title" className="sidebar-view">
        <ErrorPanel title="Project unavailable" message={getApiErrorMessage(projectQuery.error)} />
      </section>
    );
  }

  if (!projectQuery.data) {
    return (
      <section aria-labelledby="workflow-view-title" className="sidebar-view">
        <h2 id="workflow-view-title">Workflow</h2>
        <EmptyState title="Select a Project" description="Choose a Project to view its workflow." />
      </section>
    );
  }

  return (
    <section aria-labelledby="sidebar-view-title" className="sidebar-view">
      <QueryBoundary
        query={workflow}
        loadingLabel="Loading workflow..."
        errorTitle="Workflow unavailable"
        staleMessage="Showing saved Workflow information that may be out of date."
      >
        {(data) => <WorkflowStepper key={activeProjectId} workflow={data} projectId={activeProjectId} />}
      </QueryBoundary>
    </section>
  );
}
