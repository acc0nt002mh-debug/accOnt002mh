import { ApiProblemError } from "../../api/errors";
import { EmptyState } from "../../components/EmptyState";
import { Link, useParams } from "react-router";
import { StatusBadge } from "../../components/StatusBadge";
import { QueryBoundary } from "../../components/QueryBoundary";
import { useProject, useProjectWorkflow } from "./hooks";
import { useProjectJobs } from "../sources/hooks";
import { ArchivedBanner } from "./ArchivedBanner";
import { NextStepCard } from "./NextStepCard";
import { ActiveOperations } from "./ActiveOperations";
import { ProjectAttentionList } from "./ProjectAttentionList";
import { ProjectDatasetsTable } from "./ProjectDatasetsTable";

export function ProjectOverviewPage() {
  const pid = useParams().pid;
  const project = useProject(pid);
  const workflow = useProjectWorkflow(pid, Boolean(project.data));
  const jobs = useProjectJobs(pid, Boolean(project.data));

  if (!pid) {
    return <EmptyState title="Project not found" description="The Project ID is missing from this route." />;
  }

  if (
    project.isError &&
    !project.data &&
    project.error instanceof ApiProblemError &&
    project.error.code === "PROJECT_NOT_FOUND"
  ) {
    return (
      <section className="project-page" aria-labelledby="project-not-found-title">
        <div className="empty-state">
          <h1 id="project-not-found-title">Project not found</h1>
          <p>This Project does not exist or is no longer available. The current URL has been preserved.</p>
          <Link className="button button--secondary" to="/">Go to Projects</Link>
        </div>
      </section>
    );
  }

  return (
    <QueryBoundary
      query={project}
      loadingLabel="Loading Project..."
      errorTitle="Project unavailable"
      staleMessage="Showing the last saved Project details, which may be out of date."
    >
      {(data) => (
        <div className="project-page">
          <header className="project-page__header">
            <h1>{data.name}</h1>
            <StatusBadge status={data.status} />
            <Link className="button button--secondary" to={`/p/${encodeURIComponent(data.id)}/sources`}>
              Open Sources
            </Link>
            <Link className="button button--secondary" to={`/p/${encodeURIComponent(data.id)}/datasets`}>
              Open Datasets
            </Link>
          </header>
          {data.status === "archived" ? <ArchivedBanner pid={data.id} /> : null}
          <QueryBoundary
            query={workflow}
            loadingLabel="Loading Workflow..."
            errorTitle="Workflow unavailable"
            staleMessage="Showing the last saved Workflow state, which may be out of date."
          >
            {(workflowData) => (
              <>
                <NextStepCard projectId={data.id} workflow={workflowData} jobs={jobs.data?.items ?? []} />
                <ActiveOperations projectId={data.id} workflow={workflowData} query={jobs} />
                <ProjectAttentionList
                  projectId={data.id}
                  workflow={workflowData}
                  jobs={jobs.data?.items ?? []}
                />
                <ProjectDatasetsTable projectId={data.id} datasets={workflowData.datasets} />
              </>
            )}
          </QueryBoundary>
          <section aria-labelledby="project-summary-title" className="project-summary">
            <h2 id="project-summary-title">Project summary</h2>
            {data.description ? <p>{data.description}</p> : null}
            <dl className="project-summary__counts">
              <div><dt>Sources</dt><dd>{data.counts.sources}</dd></div>
              <div><dt>Datasets</dt><dd>{data.counts.datasets}</dd></div>
              <div><dt>Valid versions</dt><dd>{data.counts.valid_versions}</dd></div>
            </dl>
            {data.counts.sources === 0 ? (
              <p className="project-summary__empty">No Sources have been added to this Project yet.</p>
            ) : null}
          </section>
        </div>
      )}
    </QueryBoundary>
  );
}
