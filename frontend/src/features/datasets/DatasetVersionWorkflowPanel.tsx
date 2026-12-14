import { Link } from "react-router";
import type { DatasetVersionWorkflow, WorkflowNode } from "../../api/contracts";
import { useDatasetVersionWorkflow } from "./hooks";
import {
  getSafeWorkflowAction,
  getVersionWorkflowStageLabel,
  getWorkflowEvidenceLabel,
  getWorkflowNextActionMessage,
  getWorkflowReasonMessage,
  getWorkflowStatusLabel,
  type SafeWorkflowAction,
} from "../workflowStatusPresentation";

interface DatasetVersionWorkflowPanelProps {
  projectId: string;
  datasetId: string;
  versionId: string;
  sourceId: string;
}

function ActionLink({ action }: { action: SafeWorkflowAction }) {
  return <Link className="dataset-version-workflow__action" to={action.route}>{action.label}</Link>;
}

function NodeItem({
  node,
  workflow,
  projectId,
  datasetId,
  versionId,
  sourceId,
}: {
  node: WorkflowNode;
  workflow: DatasetVersionWorkflow;
  projectId: string;
  datasetId: string;
  versionId: string;
  sourceId: string;
}) {
  const stageLabel = getVersionWorkflowStageLabel(node.stage) ?? "Workflow step unavailable";
  const selectedAsNext = workflow.next_action?.stage === node.stage && node.stage !== "explore";
  const routeContext = { projectId, datasetId, versionId, sourceId };
  const selectedAction = selectedAsNext
    ? getSafeWorkflowAction(workflow.next_action?.action, routeContext)
    : null;
  const nodeAction = getSafeWorkflowAction(node.action, routeContext);
  const action = selectedAction ?? nodeAction;
  const label = node.stage === "baseline_profile" && node.state === "done" &&
      node.reason_code === "baseline_profile_valid" && node.evidence_refs.includes("baseline_profile")
    ? "Done · baseline"
    : getWorkflowStatusLabel(node.state, node.state === "ready" && selectedAsNext && selectedAction !== null);
  const dependencies = node.depends_on.map((dependency) =>
    getVersionWorkflowStageLabel(dependency) ?? "Prerequisite",
  );
  const evidence = node.evidence_refs.map(getWorkflowEvidenceLabel).filter((item): item is string => item !== null);

  return (
    <li className="dataset-version-workflow__node">
      <div className="dataset-version-workflow__node-heading">
        <h3>{stageLabel}</h3>
        <span className="dataset-version-workflow__state" role="status">{label}</span>
      </div>
      <p className="dataset-version-workflow__scope">
        {node.scope === "version" ? "Version scoped" : "Scope unavailable"}
        {node.optional ? " · Optional" : ""}
      </p>
      {node.reason_code ? <p className="dataset-version-workflow__reason">{getWorkflowReasonMessage(node.stage, node.reason_code)}</p> : null}
      {dependencies.length > 0 ? (
        <p className="dataset-version-workflow__metadata">Depends on: {dependencies.join(", ")}</p>
      ) : null}
      {evidence.length > 0 ? (
        <p className="dataset-version-workflow__metadata">Evidence: {evidence.join(", ")}</p>
      ) : null}
      {action && !selectedAction ? <ActionLink action={action} /> : null}
    </li>
  );
}

function WorkflowNodes({
  workflow,
  projectId,
  datasetId,
  versionId,
  sourceId,
}: {
  workflow: DatasetVersionWorkflow;
  projectId: string;
  datasetId: string;
  versionId: string;
  sourceId: string;
}) {
  if (workflow.nodes.length === 0) {
    return <p className="dataset-version-workflow__empty">No workflow status is available for this Version.</p>;
  }
  const nextActionMessage = getWorkflowNextActionMessage(workflow.next_action);
  const nextAction = getSafeWorkflowAction(workflow.next_action?.action, {
    projectId,
    datasetId,
    versionId,
    sourceId,
  });

  return (
    <>
      <ol className="dataset-version-workflow__nodes">
        {workflow.nodes.map((node, index) => (
          <NodeItem
            datasetId={datasetId}
            key={`${node.stage}-${index}`}
            node={node}
            projectId={projectId}
            sourceId={sourceId}
            versionId={versionId}
            workflow={workflow}
          />
        ))}
      </ol>
      {nextActionMessage ? (
        <div className="dataset-version-workflow__next">
          <h3>Next action</h3>
          <p>{nextActionMessage}</p>
          {nextAction ? <ActionLink action={nextAction} /> : null}
        </div>
      ) : null}
    </>
  );
}

export function DatasetVersionWorkflowPanel({
  projectId,
  datasetId,
  versionId,
  sourceId,
}: DatasetVersionWorkflowPanelProps) {
  const workflow = useDatasetVersionWorkflow(projectId, datasetId, versionId);

  if (workflow.isPending) {
    return (
      <section aria-labelledby="version-workflow-title" className="source-list-section dataset-version-workflow">
        <h2 id="version-workflow-title">Version workflow</h2>
        <p role="status">Loading Version workflow…</p>
      </section>
    );
  }

  if (workflow.isError) {
    return (
      <section aria-labelledby="version-workflow-title" className="source-list-section dataset-version-workflow">
        <h2 id="version-workflow-title">Version workflow</h2>
        <div className="dataset-version-workflow__error" role="alert">
          <p>Workflow status could not be loaded.</p>
          <button className="button button--secondary" onClick={() => void workflow.refetch()} type="button">
            Retry
          </button>
        </div>
      </section>
    );
  }

  const result = workflow.data;
  if (result.project_id !== projectId || result.dataset_id !== datasetId || result.version_id !== versionId) {
    return (
      <section aria-labelledby="version-workflow-title" className="source-list-section dataset-version-workflow">
        <h2 id="version-workflow-title">Version workflow</h2>
        <div className="dataset-version-workflow__error" role="alert">
          <p>Workflow status is unavailable for this Dataset Version.</p>
          <button className="button button--secondary" onClick={() => void workflow.refetch()} type="button">
            Retry
          </button>
        </div>
      </section>
    );
  }

  return (
    <section aria-labelledby="version-workflow-title" className="source-list-section dataset-version-workflow">
      <h2 id="version-workflow-title">Version workflow</h2>
      <p className="dataset-version-workflow__intro">
        Status is derived from this Dataset Version and its persisted workflow evidence.
      </p>
      <WorkflowNodes
        datasetId={datasetId}
        projectId={projectId}
        sourceId={sourceId}
        versionId={versionId}
        workflow={result}
      />
    </section>
  );
}
