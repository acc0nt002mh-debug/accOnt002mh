import type { JobOut } from "../../api/contracts";

export type JobPresentationState = JobOut["state"];
export type JobPresentationPhase = NonNullable<JobOut["phase"]>;
type JobStage = JobOut["progress"]["stage"];
type JobUnit = JobOut["progress"]["unit"];

/** JobOut and WorkflowJobDetail both satisfy this presentation input. */
export interface JobPresentationInput {
  state: JobPresentationState;
  phase?: JobPresentationPhase | null;
  progress?: JobOut["progress"];
  stage?: JobStage | null;
  completed?: number;
  total?: number;
  unit?: JobUnit;
  recovered?: boolean;
  error_code?: string | null;
  error_category?: JobOut["error_category"];
  failure_stage?: JobOut["failure_stage"];
}

export interface JobPresentation {
  stateLabel: string;
  summary: string;
  activePhase: JobPresentationPhase | null;
  phaseLabel: string | null;
  progressLabel: string | null;
  failureMessage: string | null;
}

const PHASE_LABELS: Record<JobPresentationPhase, string> = {
  source_loading: "Load Source",
  source_integrity_check: "Verify Source integrity",
  resource_preflight: "Check available resources",
  csv_sniffing: "Detect delimited-text format",
  raw_text_writing: "Stage raw text",
  raw_identity_verification: "Verify staged identity",
  ndjson_text_staging: "Stage NDJSON records",
  schema_census: "Infer schema",
  typed_parquet_writing: "Write canonical Parquet",
  profiling: "Compute profile",
  parquet_validation: "Validate Parquet",
  raw_parquet_validation: "Validate Raw Text Parquet",
  typed_parquet_validation: "Validate canonical Parquet",
  source_revalidation: "Recheck original Source",
  artifact_hashing: "Hash output artifacts",
  publication: "Publish Dataset Version",
  existing_parquet_validation: "Validate existing Parquet",
};

const STAGE_LABELS: Partial<Record<JobStage, string>> = {
  validating: "Validating",
  converting: "Converting",
  verifying: "Verifying",
  publishing: "Publishing",
  profiling: "Profiling",
};

function stateLabel(state: JobPresentationState): string {
  switch (state) {
    case "queued": return "Waiting for a worker";
    case "running": return "Running";
    case "cancel_requested": return "Cancellation pending";
    case "succeeded": return "Completed";
    case "failed": return "Failed";
    case "cancelled": return "Cancelled";
  }
}

export function getJobPhaseLabel(value: unknown): string | null {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(PHASE_LABELS, value)
    ? PHASE_LABELS[value as JobPresentationPhase]
    : null;
}

const SAFE_FAILURE_MESSAGES: Record<string, string> = {
  "EMPTY_DATASET_OUTPUT|raw_text_writing|conversion":
    "No data records were parsed; no Dataset Version was published.",
  "SOURCE_INTEGRITY_MISMATCH|source_integrity_check|integrity":
    "The Source integrity check failed.",
  "SOURCE_INTEGRITY_METADATA_MISSING|source_integrity_check|integrity":
    "Source integrity metadata is unavailable.",
  "SOURCE_FORMAT_UNSUPPORTED|csv_sniffing|input_format":
    "This Source format is not supported for conversion.",
  "SOURCE_TOO_LARGE|resource_preflight|resource_limit":
    "The Source exceeds the configured conversion size limit.",
  "INSUFFICIENT_DISK_SPACE|resource_preflight|resource_limit":
    "Available storage is insufficient to begin conversion.",
  "SOURCE_ARTIFACT_UNAVAILABLE|source_loading|storage_io":
    "The stored Source artifact is unavailable.",
  "STORAGE_UNAVAILABLE|source_loading|storage_io":
    "Required local storage is unavailable.",
};

function safeFailureMessage(input: JobPresentationInput): string | null {
  if (input.state !== "failed") return null;
  const code = input.error_code;
  const stage = input.failure_stage;
  const category = input.error_category;
  if (typeof code === "string" && typeof stage === "string" && typeof category === "string") {
    const exact = SAFE_FAILURE_MESSAGES[`${code}|${stage}|${category}`];
    if (exact) return exact;
    if (code === "CONVERSION_FAILED" && category === "conversion" && getJobPhaseLabel(stage)) {
      return `Conversion stopped during ${getJobPhaseLabel(stage)?.toLowerCase()}.`;
    }
  }
  return "The operation could not be completed. Review its safe workflow status.";
}

export function getJobPresentation(input: JobPresentationInput): JobPresentation {
  const progress = input.progress;
  const state = input.state;
  const phase = input.phase ?? null;
  const stage = progress?.stage ?? input.stage ?? null;
  const completed = progress?.completed ?? input.completed ?? 0;
  const total = progress?.total ?? input.total ?? 0;
  const unit = progress?.unit ?? input.unit ?? "items";

  // A recovered run can retain an earlier phase and counters from its prior attempt.
  const recovered = state === "running" && input.recovered === true;
  // A stored phase and counters can survive requeue or terminal transitions.
  // They describe active work only while the Job itself is running.
  const activePhase = state === "running" && !recovered ? phase : null;
  const phaseLabel = activePhase ? PHASE_LABELS[activePhase] : null;
  const stageLabel = state === "running" && !recovered && !phaseLabel && stage
    ? STAGE_LABELS[stage] ?? null
    : null;
  const progressLabel = state === "running" && !recovered && total > 0
    ? `${completed.toLocaleString()} of ${total.toLocaleString()} ${unit}`
    : null;
  const label = recovered ? "Running — recovered" : stateLabel(state);
  const currentStep = phaseLabel ?? stageLabel;

  const summary = recovered
    ? label
    : state === "running"
    ? [currentStep ? `${label} · ${currentStep}` : label, progressLabel]
      .filter((part): part is string => part !== null)
      .join(" · ")
    : label;

  return {
    stateLabel: label,
    summary,
    activePhase,
    phaseLabel,
    progressLabel,
    failureMessage: safeFailureMessage(input),
  };
}
