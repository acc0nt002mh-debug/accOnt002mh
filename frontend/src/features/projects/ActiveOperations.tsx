import type { UseQueryResult } from "@tanstack/react-query";
import { Link } from "react-router";
import type { JobOut, JobPage, WorkflowOut } from "../../api/contracts";
import {
  getActiveOperationDatasetRoute,
  getActiveOperationDetail,
  getActiveOperationLabel,
  getActiveOperationSourceRoute,
  getActiveProjectJobs,
} from "./projectOverviewPresentation";

function relatedSourceAction(job: JobOut): string {
  if (job.kind === "source_conversion") return "View conversion progress";
  if (job.kind === "source_upload") return "Open Source intake";
  return "Open related Source";
}

export function ActiveOperations({
  projectId,
  workflow,
  query,
}: {
  projectId: string;
  workflow: WorkflowOut;
  query: UseQueryResult<JobPage, Error>;
}) {
  const datasets = workflow.datasets;
  const jobs = query.data?.items ?? [];
  const active = getActiveProjectJobs(jobs, projectId);

  return (
    <section aria-labelledby="active-operations-title" className="project-overview-section active-operations">
      <h2 id="active-operations-title">Active Operations</h2>
      {query.isPending && !query.data ? <p role="status">Loading active operations…</p> : null}
      {query.isError && !query.data ? (
        <div role="alert" className="active-operations__error">
          <p>Active operations are unavailable right now.</p>
          <button className="button button--secondary" onClick={() => void query.refetch()} type="button">Retry</button>
        </div>
      ) : null}
      {query.isRefetchError && query.data ? (
        <div role="status" className="query-sync-error">
          <span>Could not refresh active operations. Showing the last available snapshot.</span>
          <button className="button button--secondary" onClick={() => void query.refetch()} type="button">Retry</button>
        </div>
      ) : null}
      {query.isFetching && query.data && !query.isRefetchError ? <p role="status">Updating operations…</p> : null}
      {query.data && active.length === 0 ? <p className="project-overview-section__empty">No active operations.</p> : null}
      {query.data && active.length > 0 ? (
        <ul className="active-operations__list">
          {active.map((job) => {
            const dataset = datasets.find((item) => item.dataset_id === job.dataset_id);
            const sourceRoute = getActiveOperationSourceRoute(projectId, job.source_id);
            return (
              <li key={job.id}>
                <div className="active-operations__main">
                  <strong>{getActiveOperationLabel(job)}</strong>
                  <span>
                    {job.dataset_id
                      ? dataset?.name ?? "Dataset name unavailable"
                      : "Project Source"}
                  </span>
                  <span role={job.state === "queued" || job.state === "running" || job.state === "cancel_requested" ? "status" : undefined}>
                    {getActiveOperationDetail(job, workflow)}
                  </span>
                  <small>Job {job.id}</small>
                </div>
                <div className="active-operations__links">
                  {job.dataset_id ? (
                    <Link to={getActiveOperationDatasetRoute(projectId, job.dataset_id)}>
                      {dataset ? "Open Dataset" : "Open Dataset details"}
                    </Link>
                  ) : null}
                  <Link to={sourceRoute}>{relatedSourceAction(job)}</Link>
                </div>
              </li>
            );
          })}
        </ul>
      ) : null}
      {query.data && query.data.items.length >= query.data.limit ? (
        <p className="active-operations__limit">This list reflects the latest {query.data.limit} Project Jobs returned by the API.</p>
      ) : null}
    </section>
  );
}
