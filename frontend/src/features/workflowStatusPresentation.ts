import type {
  WorkflowActionRef,
  WorkflowNodeReason,
  WorkflowNodeStage,
  WorkflowNodeState,
  WorkflowOut,
  WorkflowReadNextAction,
} from "../api/contracts";

type ProjectWorkflowState = WorkflowOut["stages"][number]["status"];

const NODE_STAGE_LABELS: Record<WorkflowNodeStage, string> = {
  canonical: "Canonical data",
  baseline_profile: "Baseline Profile",
  extended_profile: "Extended Profile",
  explore: "Explore",
  quality: "Quality",
  cleaning_proposal: "Cleaning Proposal",
  plan: "Plan",
};

const WORKFLOW_STATUS_LABELS: Record<WorkflowNodeState | ProjectWorkflowState, string> = {
  unavailable: "Not available yet",
  blocked: "Blocked by a prerequisite",
  ready: "Ready",
  running: "Running",
  done: "Done",
  failed: "Needs attention",
  cancelled: "Cancelled",
  not_started: "Not started",
  needs_attention: "Needs attention",
  stale: "Needs refresh",
};

const REASON_MESSAGES: Partial<
  Record<WorkflowNodeStage, Partial<Record<WorkflowNodeReason, string>>>
> = {
  canonical: {
    canonical_valid: "The published Dataset Version passed the canonical validity checks.",
    integrity_mismatch: "Source integrity did not match. Canonical data needs review.",
    publication_metadata_invalid: "Published Version metadata did not pass consistency checks.",
    publication_invalid: "The published Version did not pass the workflow consistency checks.",
    canonical_required: "A valid Canonical Dataset Version is required first.",
    intake_failed: "Source intake failed. Review the Sources page for its safe status.",
    intake_cancelled: "Source intake was cancelled.",
    intake_in_progress: "Source intake is still in progress.",
    conversion_failed: "The latest conversion failed. The original Source remains preserved.",
    conversion_cancelled: "The latest conversion was cancelled.",
    conversion_in_progress: "A conversion Job is in progress.",
    source_without_version: "A stored Source does not yet have a valid Dataset Version.",
    no_source: "Add a Source before creating Canonical data.",
    no_dataset: "Choose a Dataset before creating a Dataset Version.",
  },
  baseline_profile: {
    baseline_profile_valid: "The baseline profile matches this Dataset Version.",
    baseline_profile_missing: "The baseline profile record is missing.",
    baseline_profile_invalid: "The baseline profile did not match this Dataset Version.",
    canonical_required: "A valid Canonical Dataset Version is required first.",
  },
  extended_profile: {
    profile_run_unavailable: "Independent Extended Profile runs are not available yet.",
  },
  explore: {
    explore_unavailable: "Explore execution is not available yet. This stage is optional.",
  },
  quality: {
    quality_unavailable: "Quality checks are not available yet.",
  },
  cleaning_proposal: {
    cleaning_proposal_unavailable: "Cleaning proposals are not available yet.",
  },
  plan: {
    plan_unavailable: "Persisted Plan and approval workflows are not available yet.",
  },
};

const EVIDENCE_LABELS: Record<
  "dataset_version" | "conversion_job" | "published_artifact" | "baseline_profile",
  string
> = {
  dataset_version: "Dataset Version record",
  conversion_job: "Conversion Job record",
  published_artifact: "Validated Parquet artifact",
  baseline_profile: "Baseline profile record",
};

const ACTION_LABELS: Record<WorkflowActionRef["kind"], string> = {
  open_sources: "Open Sources",
  open_datasets: "Open Datasets",
  open_dataset_version: "Open Dataset Version",
  choose_dataset_for_conversion: "Choose Dataset for conversion",
};

const NEXT_ACTION_LABELS: Record<WorkflowReadNextAction["kind"], string> = {
  attention_required: "Review the recorded workflow status.",
  wait_for_job: "A Job is in progress.",
  add_source: "Add a Source to this Project.",
  create_dataset: "Open Datasets to choose a Dataset.",
  choose_dataset_for_conversion: "Choose a Dataset for this Source.",
  capability_unavailable: "The requested workflow capability is not available yet.",
  open_dataset_version: "Open the published Dataset Version.",
};

const EXPLORE_STAGE = "explore";

export function getWorkflowStatusLabel(value: unknown, selectedForUserAction = false): string {
  if (typeof value !== "string" || !Object.prototype.hasOwnProperty.call(WORKFLOW_STATUS_LABELS, value)) {
    return "Status unavailable";
  }
  if (value === "ready" && selectedForUserAction) return "Waiting for you";
  return WORKFLOW_STATUS_LABELS[value as keyof typeof WORKFLOW_STATUS_LABELS];
}

export function getWorkflowStatusClass(value: unknown): "done" | "running" | "needs_attention" | "neutral" {
  if (value === "done" || value === "running" || value === "needs_attention") return value;
  return "neutral";
}

export function getWorkflowAttentionLabel(value: unknown): string {
  if (value === "none") return "No active issue recorded";
  if (value === "needs_attention") return "Needs attention";
  return "Status unavailable";
}

export function getSourceIntakeStatusLabel(value: unknown): string {
  switch (value) {
    case "receiving": return "Receiving";
    case "stored": return "Stored";
    case "failed": return "Failed";
    default: return "Status unavailable";
  }
}

export function getSourceIntegrityStatusLabel(value: unknown): string {
  switch (value) {
    case "unverified": return "Not verified";
    case "verified": return "Verified";
    case "mismatch": return "Mismatch";
    default: return "Status unavailable";
  }
}

export function getJobErrorCategoryLabel(value: unknown): string | null {
  switch (value) {
    case "conversion": return "conversion";
    case "input_format": return "input format";
    case "integrity": return "integrity";
    case "resource_limit": return "resource limit";
    case "storage_io": return "storage I/O";
    case "database": return "database";
    case "worker_internal": return "worker";
    case "publication": return "publication";
    default: return null;
  }
}

export function getVersionWorkflowStageLabel(value: unknown): string | null {
  if (typeof value !== "string" || !Object.prototype.hasOwnProperty.call(NODE_STAGE_LABELS, value)) {
    return null;
  }
  return NODE_STAGE_LABELS[value as WorkflowNodeStage];
}

export function getWorkflowReasonMessage(stage: unknown, reason: unknown): string {
  if (typeof stage !== "string" || typeof reason !== "string" ||
      !Object.prototype.hasOwnProperty.call(REASON_MESSAGES, stage)) {
    return "No safe reason details are available.";
  }
  const stageMessages = REASON_MESSAGES[stage as WorkflowNodeStage];
  if (!stageMessages || !Object.prototype.hasOwnProperty.call(stageMessages, reason)) {
    return "No safe reason details are available.";
  }
  const message = stageMessages[reason as WorkflowNodeReason];
  return typeof message === "string" ? message : "No safe reason details are available.";
}

export function getWorkflowEvidenceLabel(value: unknown): string | null {
  if (typeof value !== "string" || !Object.prototype.hasOwnProperty.call(EVIDENCE_LABELS, value)) {
    return null;
  }
  return EVIDENCE_LABELS[value as keyof typeof EVIDENCE_LABELS];
}

export interface WorkflowRouteContext {
  projectId: string;
  datasetId: string;
  versionId: string;
  sourceId?: string | null;
}

export interface SafeWorkflowAction {
  label: string;
  route: string;
}

export function getSafeWorkflowAction(
  action: unknown,
  context: WorkflowRouteContext,
): SafeWorkflowAction | null {
  if (typeof action !== "object" || action === null) return null;
  const candidate = action as Partial<WorkflowActionRef>;
  if (typeof candidate.kind !== "string" || typeof candidate.route !== "string") return null;

  const project = encodeURIComponent(context.projectId);
  let expectedRoute: string | null = null;
  switch (candidate.kind) {
    case "open_sources":
      expectedRoute = `/p/${project}/sources`;
      break;
    case "open_datasets":
      expectedRoute = `/p/${project}/datasets`;
      break;
    case "open_dataset_version":
      expectedRoute = `/p/${project}/datasets/${encodeURIComponent(context.datasetId)}` +
        `/versions/${encodeURIComponent(context.versionId)}`;
      break;
    case "choose_dataset_for_conversion":
      if (typeof context.sourceId === "string") {
        expectedRoute = `/p/${project}/sources#source-${encodeURIComponent(context.sourceId)}`;
      }
      break;
  }
  if (expectedRoute === null || candidate.route !== expectedRoute) return null;
  return { label: ACTION_LABELS[candidate.kind], route: expectedRoute };
}

export function getWorkflowNextActionMessage(action: unknown): string | null {
  if (typeof action !== "object" || action === null) return null;
  const candidate = action as Partial<WorkflowReadNextAction>;
  if (candidate.stage === EXPLORE_STAGE) return null;
  if (typeof candidate.kind !== "string" || !Object.prototype.hasOwnProperty.call(NEXT_ACTION_LABELS, candidate.kind)) {
    return "No supported next action is available.";
  }
  if (candidate.kind === "capability_unavailable") {
    const stageLabel = getVersionWorkflowStageLabel(candidate.stage);
    return stageLabel ? `${stageLabel} is not available yet.` : "The requested capability is not available yet.";
  }
  return NEXT_ACTION_LABELS[candidate.kind as WorkflowReadNextAction["kind"]];
}
