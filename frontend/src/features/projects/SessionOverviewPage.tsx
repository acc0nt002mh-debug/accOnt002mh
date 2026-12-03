import { ApiProblemError, getApiErrorMessage } from "../../api/errors";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { StatusBadge } from "../../components/StatusBadge";
import { Link, useParams } from "react-router";
import { useProject, useProjectWorkflow } from "./hooks";
import { ArchivedBanner } from "./ArchivedBanner";
import { NextStepCard } from "./NextStepCard";

export function SessionOverviewPage() {
  const pid = useParams().pid;
  const project = useProject(pid);
  const workflow = useProjectWorkflow(pid, project.isSuccess);

  if (!pid) {
    return (
      <EmptyState title="Project not found" description="The Project ID is missing from this route." />
    );
  }

  if (project.isError && project.error instanceof ApiProblemError && project.error.code === "PROJECT_NOT_FOUND") {
    return (
      <section className="project-page" aria-labelledby="project-not-found-title">
        <div className="empty-state">
          <h1 id="project-not-found-title">Project not found</h1>
          <p>This Project does not exist or is no longer available. The current URL has been preserved.</p>
          <Link className="button button--secondary" to="/">Go to Home</Link>
        </div>
      </section>
    );
  }

  if (project.isPending) {
    return <p className="query-loading" role="status">Loading session...</p>;
  }

  if (project.isError) {
    return (
      <ErrorPanel
        title="Session unavailable"
        message={getApiErrorMessage(project.error)}
        onRetry={() => void project.refetch()}
      />
    );
  }

  return (
    <div className="project-page">
      <header className="project-page__header">
        <h1>{project.data.name}</h1>
        <StatusBadge status={project.data.status} />
      </header>
      {project.data.status === "archived" ? <ArchivedBanner pid={project.data.id} /> : null}
      <section aria-labelledby="project-summary-title" className="project-summary">
        <h2 id="project-summary-title">Project summary</h2>
        {project.data.description ? <p>{project.data.description}</p> : null}
        <dl className="project-summary__counts">
          <div><dt>Sources</dt><dd>{project.data.counts.sources}</dd></div>
          <div><dt>Datasets</dt><dd>{project.data.counts.datasets}</dd></div>
          <div><dt>Valid versions</dt><dd>{project.data.counts.valid_versions}</dd></div>
        </dl>
      </section>
      {workflow.isPending ? (
        <p className="query-loading" role="status">Loading workflow...</p>
      ) : null}
      {workflow.isError ? (
        <ErrorPanel
          title="Workflow unavailable"
          message={getApiErrorMessage(workflow.error)}
          onRetry={() => void workflow.refetch()}
        />
      ) : null}
      {workflow.data ? <NextStepCard workflow={workflow.data} /> : null}
    </div>
  );
}
