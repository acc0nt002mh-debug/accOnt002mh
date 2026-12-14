import type { JobOut, WorkflowNode, WorkflowOut, WorkflowReadNextAction } from "../../api/contracts";
import {
  getWorkflowNextActionMessage,
  getWorkflowReasonMessage,
  getVersionWorkflowStageLabel,
} from "../workflowStatusPresentation";
import { getJobPhaseLabel, getJobPresentation } from "../sources/jobPresentation";

type ProjectDataset = WorkflowOut["datasets"][number];

export interface ProjectActionLink {
  label: string;
  route: string;
}

export interface ProjectNextActionPresentation {
  message: string;
  link: ProjectActionLink | null;
  complete: boolean;
}

export interface ProjectAttentionItem {
  id: string;
  datasetName: string;
  versionLabel: string;
  stageLabel: string;
  message: string;
  route: string;
  linkLabel: string;
}

const PROJECT_STAGE_LABELS: Record<string, string> = {
  intake: "Source intake",
  canonical: "Canonical data",
  profile: "Profile",
  quality: "Quality",
  cleaning_proposal: "Cleaning proposal",
};

function routeForVersion(projectId: string, datasetId: string, versionId: string): string {
  return `/p/${encodeURIComponent(projectId)}/datasets/${encodeURIComponent(datasetId)}` +
    `/versions/${encodeURIComponent(versionId)}`;
}

function routeForDataset(projectId: string, datasetId: string): string {
  return `/p/${encodeURIComponent(projectId)}/datasets/${encodeURIComponent(datasetId)}`;
}

function routeForSource(projectId: string, sourceId: string): string {
  return `/p/${encodeURIComponent(projectId)}/sources#source-${encodeURIComponent(sourceId)}`;
}

function routeForProjectAction(
  projectId: string,
  action: WorkflowReadNextAction,
): ProjectActionLink | null {
  switch (action.kind) {
    case "add_source":
      return { label: "Open Sources", route: `/p/${encodeURIComponent(projectId)}/sources` };
    case "create_dataset":
      return { label: "Open Datasets", route: `/p/${encodeURIComponent(projectId)}/datasets` };
    case "choose_dataset_for_conversion":
      return typeof action.source_id === "string" && action.source_id.length > 0
        ? { label: "Choose a Dataset", route: routeForSource(projectId, action.source_id) }
        : null;
    case "open_dataset_version":
      return typeof action.dataset_id === "string" && typeof action.version_id === "string"
        ? {
            label: "Open Dataset Version",
            route: routeForVersion(projectId, action.dataset_id, action.version_id),
          }
        : null;
    case "attention_required":
      if (typeof action.dataset_id === "string" && typeof action.version_id === "string") {
        return {
          label: "Review affected Version",
          route: routeForVersion(projectId, action.dataset_id, action.version_id),
        };
      }
      if (typeof action.source_id === "string") {
        return { label: "Review Source", route: routeForSource(projectId, action.source_id) };
      }
      return typeof action.dataset_id === "string"
        ? { label: "Review Dataset", route: routeForDataset(projectId, action.dataset_id) }
        : null;
    case "wait_for_job":
      if (typeof action.source_id === "string") {
        return { label: "Open related Source", route: routeForSource(projectId, action.source_id) };
      }
      return typeof action.dataset_id === "string"
        ? { label: "Open Dataset", route: routeForDataset(projectId, action.dataset_id) }
        : null;
    case "capability_unavailable":
      return null;
  }
}

function actionJob(
  action: WorkflowReadNextAction,
  projectId: string,
  jobs: JobOut[],
): JobOut | undefined {
  if (typeof action.job_id !== "string") return undefined;
  return jobs.find((job) =>
    job.id === action.job_id &&
    job.project_id === projectId &&
    (typeof action.dataset_id !== "string" || job.dataset_id === action.dataset_id) &&
    (typeof action.source_id !== "string" || job.source_id === action.source_id),
  );
}

function stageLabel(value: unknown): string {
  if (typeof value !== "string") return "Stage unavailable";
  return PROJECT_STAGE_LABELS[value] ?? getVersionWorkflowStageLabel(value) ?? "Stage unavailable";
}

function safeAttentionReason(action: WorkflowReadNextAction): string {
  if (action.reason_code === "intake_failed") return "Source intake failed.";
  if (action.reason_code === "integrity_mismatch") return "Source integrity needs review.";
  return getWorkflowReasonMessage(action.stage, action.reason_code);
}

function datasetById(workflow: WorkflowOut, datasetId: unknown): ProjectDataset | undefined {
  return typeof datasetId === "string"
    ? workflow.datasets.find((dataset) => dataset.dataset_id === datasetId)
    : undefined;
}

function nodeFor(dataset: ProjectDataset, stage: WorkflowNode["stage"]): WorkflowNode | undefined {
  return dataset.latest_valid_nodes.find((node) => node.stage === stage);
}

function requiredWorkflowComplete(dataset: ProjectDataset | undefined, versionId?: string | null): boolean {
  if (!dataset?.latest_valid_version) return false;
  if (versionId && dataset.latest_valid_version.version_id !== versionId) return false;
  return nodeFor(dataset, "canonical")?.state === "done" &&
    nodeFor(dataset, "baseline_profile")?.state === "done";
}

function allRequiredWorkflowComplete(workflow: WorkflowOut): boolean {
  return workflow.datasets.length > 0 && workflow.datasets.every((dataset) =>
    requiredWorkflowComplete(dataset),
  );
}

function operationLabel(job: JobOut | undefined): string {
  switch (job?.kind) {
    case "source_upload": return "Source upload";
    case "source_conversion": return "Dataset Version conversion";
    case "source_profile": return "Profile operation";
    default: return "Project operation";
  }
}

function recoveredEvidence(job: JobOut, workflow: WorkflowOut): boolean | undefined {
  const datasetOperation = workflow.datasets.find((dataset) =>
    dataset.latest_operation?.job_id === job.id && dataset.dataset_id === job.dataset_id,
  )?.latest_operation;
  if (datasetOperation) return datasetOperation.recovered;

  for (const stage of workflow.stages) {
    for (const source of stage.source_details) {
      for (const detail of [source.upload_job, source.conversion_job]) {
        if (detail?.job_id === job.id) return detail.recovered;
      }
    }
  }
  return undefined;
}

function waitMessage(
  action: WorkflowReadNextAction,
  workflow: WorkflowOut,
  projectId: string,
  jobs: JobOut[],
): string {
  const job = actionJob(action, projectId, jobs);
  const dataset = datasetById(workflow, action.dataset_id);
  const operation = operationLabel(job);
  const target = dataset ? ` for ${dataset.name}` : " for this Project";
  if (!job) return `A Project operation is in progress${target}. Its current progress is not available in this response.`;
  if (job.state === "queued") return `${operation}${target} is waiting for a worker.`;
  if (job.state === "cancel_requested") return `Cancellation is pending for ${operation.toLowerCase()}${target}.`;
  if (job.state === "running") return `${operation}${target}: ${getActiveOperationDetail(job, workflow)}.`;
  return `The recorded ${operation.toLowerCase()}${target} is being reconciled. Refresh the Project workflow for its current status.`;
}

export function getProjectNextActionPresentation(
  workflow: WorkflowOut,
  projectId: string,
  jobs: JobOut[] = [],
): ProjectNextActionPresentation {
  if (!Object.prototype.hasOwnProperty.call(workflow, "next_action")) {
    return { message: "Project next action is unavailable in this workflow response.", link: null, complete: false };
  }

  const action = workflow.next_action;
  if (action === null) {
    return allRequiredWorkflowComplete(workflow)
      ? {
          message: "Canonical data and baseline profiles are complete for every Dataset. Further capabilities are not available yet.",
          link: null,
          complete: true,
        }
      : { message: "No next action is recorded for this Project.", link: null, complete: false };
  }
  if (!action || typeof action !== "object" || typeof action.kind !== "string") {
    return { message: "No supported next action is available.", link: null, complete: false };
  }

  const dataset = datasetById(workflow, action.dataset_id);
  const link = routeForProjectAction(projectId, action);
  switch (action.kind) {
    case "add_source":
      return {
        message: action.reason_code === "no_source"
          ? "Add the first Source to this Project."
          : "Add a Source to this Project.",
        link,
        complete: false,
      };
    case "create_dataset":
      return { message: "Create a Dataset to organize this Project's Sources.", link, complete: false };
    case "choose_dataset_for_conversion":
      return {
        message: "Choose a Dataset for the stored Source before creating a Dataset Version.",
        link,
        complete: false,
      };
    case "wait_for_job":
      return { message: waitMessage(action, workflow, projectId, jobs), link, complete: false };
    case "attention_required": {
      const job = actionJob(action, projectId, jobs);
      const sourceOnly = !dataset && typeof action.source_id === "string";
      const failedJob = job?.state === "failed" ? getJobPresentation(job).failureMessage : null;
      const issue = failedJob ?? safeAttentionReason(action);
      const affectedStage = stageLabel(job?.failure_stage ?? action.stage);
      if (dataset && action.version_id) {
        const version = dataset.latest_valid_version?.version_id === action.version_id
          ? `Version ${dataset.latest_valid_version.version_number}`
          : "the affected Version";
        return {
          message: `${dataset.name}, ${version} needs attention in ${affectedStage}. ${issue}`,
          link,
          complete: false,
        };
      }
      if (dataset) {
        return {
          message: `${dataset.name} needs attention in ${affectedStage}. No Version was published for this attempt. ${issue}`,
          link,
          complete: false,
        };
      }
      return {
        message: sourceOnly
          ? `A Source needs attention in ${affectedStage}. ${issue}`
          : "A workflow issue needs attention, but its affected record is unavailable in this response.",
        link,
        complete: false,
      };
    }
    case "capability_unavailable": {
      if (action.stage === "explore") {
        return { message: "Optional Explore capabilities are not available yet.", link: null, complete: false };
      }
      const capability = stageLabel(action.stage);
      if (requiredWorkflowComplete(dataset, action.version_id)) {
        return {
          message: `Canonical data and baseline profile work are complete for ${dataset?.name}. ${capability} is not available yet.`,
          link: null,
          complete: true,
        };
      }
      const unavailableMessage = getWorkflowNextActionMessage(action) ?? `${capability} is not available yet.`;
      return { message: unavailableMessage, link: null, complete: false };
    }
    case "open_dataset_version": {
      if (!dataset || typeof action.version_id !== "string") {
        return { message: "The requested Dataset Version is unavailable in this workflow response.", link: null, complete: false };
      }
      const version = dataset.latest_valid_version?.version_id === action.version_id
        ? `Version ${dataset.latest_valid_version.version_number}`
        : "Dataset Version";
      return { message: `${dataset.name}, ${version} is available to review.`, link, complete: false };
    }
    default:
      return { message: "No supported next action is available.", link: null, complete: false };
  }
}

function jobForOperation(dataset: ProjectDataset, jobs: JobOut[], projectId: string): JobOut | undefined {
  const operation = dataset.latest_operation;
  if (!operation) return undefined;
  return jobs.find((job) =>
    job.id === operation.job_id &&
    job.project_id === projectId &&
    job.dataset_id === dataset.dataset_id &&
    job.source_id === operation.source_id,
  );
}

export function getProjectAttentionItems(
  workflow: WorkflowOut,
  jobs: JobOut[],
  projectId: string,
): ProjectAttentionItem[] {
  return workflow.datasets.flatMap((dataset) => {
    if (dataset.attention_state !== "needs_attention") return [];
    const operation = dataset.latest_operation;
    const job = jobForOperation(dataset, jobs, projectId);
    const hasVersion = typeof dataset.attention_version_id === "string";
    const stage = hasVersion
      ? stageLabel(dataset.attention_stage)
      : stageLabel(job?.failure_stage ?? dataset.attention_stage);
    const failure = job?.state === "failed" ? getJobPresentation(job).failureMessage : null;
    const reason = getWorkflowReasonMessage(dataset.attention_stage, dataset.attention_reason_code);
    const message = !hasVersion && operation?.state === "failed"
      ? `${dataset.name} has a failed conversion. No Version was published for that attempt. ${failure ?? reason}`
      : `${dataset.name} has an unresolved workflow issue. ${failure ?? reason}`;
    const route = hasVersion
      ? routeForVersion(projectId, dataset.dataset_id, dataset.attention_version_id as string)
      : operation?.source_id
        ? routeForSource(projectId, operation.source_id)
        : routeForDataset(projectId, dataset.dataset_id);
    const matchingLatestVersion = dataset.latest_valid_version?.version_id === dataset.attention_version_id
      ? dataset.latest_valid_version
      : null;
    const versionLabel = hasVersion
      ? matchingLatestVersion
        ? `Version ${matchingLatestVersion.version_number}`
        : "Affected Version"
      : "No Version published";
    return [{
      id: `${dataset.dataset_id}:${dataset.attention_version_id ?? operation?.job_id ?? "attention"}`,
      datasetName: dataset.name,
      versionLabel,
      stageLabel: stage,
      message,
      route,
      linkLabel: hasVersion ? "Open affected Version" : operation?.source_id ? "Review Source" : "Review Dataset",
    }];
  });
}

export function getActiveProjectJobs(jobs: JobOut[], projectId: string): JobOut[] {
  return jobs
    .filter((job) =>
      job.project_id === projectId &&
      ["queued", "running", "cancel_requested"].includes(job.state),
    )
    .sort((left, right) => {
      const timeOrder = Date.parse(right.updated_at) - Date.parse(left.updated_at);
      return Number.isFinite(timeOrder) && timeOrder !== 0 ? timeOrder : right.id.localeCompare(left.id);
    });
}

export function getActiveOperationLabel(job: JobOut): string {
  return operationLabel(job);
}

export function getActiveOperationSourceRoute(projectId: string, sourceId: string): string {
  return routeForSource(projectId, sourceId);
}

export function getActiveOperationDatasetRoute(projectId: string, datasetId: string): string {
  return routeForDataset(projectId, datasetId);
}

export function getActiveOperationDetail(job: JobOut, workflow: WorkflowOut): string {
  const recovered = recoveredEvidence(job, workflow);
  if (job.state === "running" && recovered === true) {
    return getJobPresentation({ ...job, recovered: true }).summary;
  }
  if (job.state === "running" && recovered === undefined) {
    return getJobPresentation({
      ...job,
      phase: null,
      progress: { ...job.progress, stage: "queued", completed: 0, total: 0 },
    }).summary;
  }
  const presentation = getJobPresentation(job);
  if (job.state === "running" && presentation.activePhase) {
    return getJobPhaseLabel(presentation.activePhase) ? presentation.summary : presentation.stateLabel;
  }
  return presentation.summary;
}
