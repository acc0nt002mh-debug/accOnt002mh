import { Link } from "react-router";
import type { WorkflowNode, WorkflowOut } from "../../api/contracts";
import { getWorkflowAttentionLabel, getWorkflowStatusClass, getWorkflowStatusLabel } from "../workflowStatusPresentation";
import { getJobPresentation } from "../sources/jobPresentation";

type Dataset = WorkflowOut["datasets"][number];
type Stage = WorkflowNode["stage"];

const TABLE_STAGES: { stage: Stage; title: string }[] = [
  { stage: "canonical", title: "Canonical" },
  { stage: "baseline_profile", title: "Baseline Profile" },
  { stage: "quality", title: "Quality" },
  { stage: "cleaning_proposal", title: "Cleaning Proposal" },
];

function stageStatus(dataset: Dataset, stage: Stage): { label: string; className: string } {
  const node = dataset.latest_valid_nodes.find((candidate) => candidate.stage === stage);
  if (node) {
    const baselineIsVerified = stage === "baseline_profile" &&
      node.state === "done" &&
      node.reason_code === "baseline_profile_valid" &&
      node.evidence_refs.includes("baseline_profile");
    const label = baselineIsVerified
      ? `${getWorkflowStatusLabel(node.state)} · baseline`
      : getWorkflowStatusLabel(node.state, node.state === "ready");
    return { label, className: getWorkflowStatusClass(node.state) };
  }

  if (stage === "canonical" && dataset.attention_state === "needs_attention") {
    return { label: getWorkflowStatusLabel("needs_attention"), className: getWorkflowStatusClass("needs_attention") };
  }

  if (stage === "canonical" && dataset.latest_operation) {
    const operation = dataset.latest_operation;
    if (operation.state === "failed") {
      return { label: getWorkflowStatusLabel("needs_attention"), className: getWorkflowStatusClass("needs_attention") };
    }
    if (["queued", "running", "cancel_requested"].includes(operation.state)) {
      const presentation = getJobPresentation(operation);
      return {
        label: presentation.stateLabel,
        className: getWorkflowStatusClass(operation.state === "running" ? "running" : "unknown"),
      };
    }
  }

  return { label: getWorkflowStatusLabel(null), className: getWorkflowStatusClass(null) };
}

function activityLabel(value: string): string {
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp)) return "Not available";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" })
    .format(new Date(timestamp));
}

function DatasetRow({ projectId, dataset }: { projectId: string; dataset: Dataset }) {
  const datasetRoute = `/p/${encodeURIComponent(projectId)}/datasets/${encodeURIComponent(dataset.dataset_id)}`;
  const version = dataset.latest_valid_version;
  const versionRoute = version
    ? `${datasetRoute}/versions/${encodeURIComponent(version.version_id)}`
    : null;

  return (
    <tr>
      <th scope="row" className="project-dataset-table__name">
        <Link to={datasetRoute}>{dataset.name}</Link>
      </th>
      <td>{dataset.version_count}</td>
      <td>
        {version && versionRoute ? (
          <>
            <Link to={versionRoute}>Version {version.version_number}</Link>
            <span className="project-dataset-table__row-count">{version.row_count.toLocaleString()} rows</span>
          </>
        ) : dataset.version_count > 0 ? "No valid Version" : "No Version yet"}
      </td>
      {TABLE_STAGES.map(({ stage, title }) => {
        const status = stageStatus(dataset, stage);
        return (
          <td key={stage} data-label={title}>
            <span className={`workflow-step__status workflow-step__status--${status.className}`}>{status.label}</span>
          </td>
        );
      })}
      <td>
        <time dateTime={dataset.last_activity}>{activityLabel(dataset.last_activity)}</time>
      </td>
      <td>
        <span className={`workflow-step__status workflow-step__status--${getWorkflowStatusClass(dataset.attention_state === "needs_attention" ? "needs_attention" : dataset.attention_state === "none" ? "done" : null)}`}>
          {getWorkflowAttentionLabel(dataset.attention_state)}
        </span>
      </td>
    </tr>
  );
}

export function ProjectDatasetsTable({ projectId, datasets }: { projectId: string; datasets: Dataset[] }) {
  return (
    <section aria-labelledby="project-datasets-title" className="project-overview-section">
      <div className="project-overview-section__heading">
        <h2 id="project-datasets-title">Datasets</h2>
        <span>{datasets.length}</span>
      </div>
      {datasets.length === 0 ? (
        <p className="project-overview-section__empty">No Datasets have been created in this Project yet.</p>
      ) : (
        <div className="project-dataset-table-container" role="region" aria-label="Project Datasets" tabIndex={0}>
          <table className="project-dataset-table">
            <caption className="visually-hidden">Datasets and their latest valid workflow status</caption>
            <thead>
              <tr>
                <th scope="col">Dataset</th>
                <th scope="col">Versions</th>
                <th scope="col">Latest valid Version</th>
                {TABLE_STAGES.map(({ stage, title }) => <th key={stage} scope="col">{title}</th>)}
                <th scope="col">Last activity</th>
                <th scope="col">Attention</th>
              </tr>
            </thead>
            <tbody>
              {datasets.map((dataset) => <DatasetRow key={dataset.dataset_id} projectId={projectId} dataset={dataset} />)}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
