import { useState } from "react";
import { Link } from "react-router";
import type {
  WorkflowOut,
  WorkflowReasonCount,
  WorkflowSourceDetail,
} from "../api/contracts";
import { ModalDialog } from "../components/ModalDialog";
import { getWorkflowStageLabel } from "../features/projects/workflowStageLabels";
import { getJobPresentation } from "../features/sources/jobPresentation";
import {
  getJobErrorCategoryLabel,
  getSourceIntegrityStatusLabel,
  getSourceIntakeStatusLabel,
  getWorkflowStatusClass,
  getWorkflowStatusLabel,
} from "../features/workflowStatusPresentation";

type WorkflowStageDetail = WorkflowOut["stages"][number];
type WorkflowReasonCode = WorkflowSourceDetail["reason_codes"][number];

const stageCopy: Record<WorkflowStageDetail["stage"], { purpose: string; input: string; output: string; readiness: string }> = {
  intake: {
    purpose: "Bring an original file into this Project while preserving its bytes.",
    input: "A selected file or a file from a configured import folder.",
    output: "A Source record with its intake and integrity states tracked separately.",
    readiness: "Sources become available to later stages after intake is stored. A stored Source can still have integrity marked not verified.",
  },
  canonical: {
    purpose: "Convert a stored Source into a validated, immutable Dataset Version.",
    input: "A stored Source whose integrity is not marked as mismatched.",
    output: "A published Dataset Version and its validated Parquet artifact.",
    readiness: "Conversions run only after an explicit user action. This overview never starts or retries a Job.",
  },
  explore: {
    purpose: "Prepare bounded, version-scoped questions about a Dataset Version.",
    input: "A valid published Dataset Version.",
    output: "The current planner can produce a deterministic proposal; local query execution and results are not available here.",
    readiness: "Explore execution is not enabled. No Agent or query is started from this stage.",
  },
  profile: {
    purpose: "Run the independent Dataset profiling stage.",
    input: "A valid published Dataset Version.",
    output: "A separately recorded profile for that version.",
    readiness: "The baseline profile written during publication does not complete this independent stage. Independent Profile execution is not enabled yet.",
  },
  quality: {
    purpose: "Evaluate a Dataset Version against explicit quality checks.",
    input: "A valid Dataset Version and configured checks.",
    output: "Quality findings linked to that Dataset Version.",
    readiness: "Quality execution is not enabled yet.",
  },
  cleaning_proposal: {
    purpose: "Prepare reviewable cleaning proposals for a Dataset Version.",
    input: "A valid Dataset Version and its approved metadata.",
    output: "A proposal for owner review; the original and published versions remain unchanged.",
    readiness: "Cleaning proposals are not enabled yet. No data is changed from this stage.",
  },
};

const reasonMessages: Record<WorkflowReasonCode, string> = {
  intake_in_progress: "Intake is still in progress.",
  intake_failed: "Intake failed. Review the upload attempt below for its recorded status and safe failure details.",
  intake_cancelled: "The upload Job was cancelled.",
  integrity_mismatch: "The integrity check reports a mismatch. Do not convert this Source until it is reviewed.",
  awaiting_upload: "This Project is waiting for a Source.",
  canonical_not_started: "No conversion has been started for this stored Source.",
  source_not_stored: "The Source is not stored yet, so Canonical Data conversion cannot begin.",
  conversion_in_progress: "A conversion Job is active.",
  conversion_failed: "The latest conversion Job failed.",
  conversion_cancelled: "The latest conversion attempt was cancelled.",
  conversion_result_missing: "The conversion Job succeeded but has no valid published Dataset Version.",
  publication_metadata_invalid: "Published Version metadata did not pass the Workflow consistency checks.",
};

const countLabels: Record<string, string> = {
  sources: "Source records",
  receiving: "Being assembled",
  stored: "Stored Sources",
  failed: "Failed intake attempts",
  cancelled: "Cancelled intake attempts",
  integrity_mismatch: "Integrity mismatches",
  stored_sources: "Stored Sources",
  integrity_mismatch_sources: "Stored Sources with integrity mismatch",
  duplicate_sources: "Duplicate-content Sources",
  sources_with_valid_versions: "Sources with a valid Version",
  sources_without_valid_versions: "Stored Sources without a valid Version",
  published_versions: "Valid Dataset Versions",
  invalid_versions: "Versions with inconsistent metadata",
  active_conversions: "Active conversions",
  failed_conversions: "Failed conversions",
  cancelled_conversions: "Cancelled conversions",
  unresolved_failed_sources: "Sources with a latest failed conversion",
  cancelled_uncovered_sources: "Uncovered Sources with a cancelled conversion",
  successful_jobs_without_versions: "Successful conversions without a valid Version",
};

function ReasonSummary({
  reasons,
  stage,
  status,
}: {
  reasons: WorkflowReasonCount[];
  stage: WorkflowStageDetail["stage"];
  status: WorkflowStageDetail["status"];
}) {
  if (reasons.length === 0) {
    let emptyMessage = "No blockers are recorded for this stage.";
    if (status === "needs_attention") {
      emptyMessage = "This stage needs attention, but no safe reason details are available.";
    } else if (stage === "intake" && status === "not_started") {
      emptyMessage = "No Sources yet. Add a Source to begin Intake.";
    } else if (stage === "canonical" && status === "not_started") {
      emptyMessage = "No stored Source is ready for Canonical Data yet.";
    } else if (status === "running") {
      emptyMessage = "Work is in progress; no error reason is currently recorded.";
    } else if (status === "done") {
      emptyMessage = "No active blockers are recorded for this completed stage.";
    }
    return <p className="workflow-stage-dialog__clear">{emptyMessage}</p>;
  }
  return (
    <ul className="workflow-stage-dialog__reasons">
      {reasons.map(({ code, count }) => (
        <li key={code}>
          <span>{Object.prototype.hasOwnProperty.call(reasonMessages, code)
            ? reasonMessages[code]
            : "No safe reason details are available."}</span>
          <span className="workflow-stage-dialog__count">{count}</span>
        </li>
      ))}
    </ul>
  );
}

function SourceDetails({
  sources,
  projectId,
  stage,
}: {
  sources: WorkflowSourceDetail[];
  projectId: string;
  stage: WorkflowStageDetail["stage"];
}) {
  if (sources.length === 0) {
    return <p className="workflow-stage-dialog__clear">No Source records are available for this stage yet.</p>;
  }

  return (
    <>
      <ul className="workflow-stage-dialog__sources">
        {sources.map((source) => {
          const next = source.next_action;
          const job = stage === "intake" ? source.upload_job : source.conversion_job;
          const versionRoute = source.latest_valid_version
            ? `/p/${encodeURIComponent(projectId)}/datasets/${encodeURIComponent(source.latest_valid_version.dataset_id)}/versions/${encodeURIComponent(source.latest_valid_version.version_id)}`
            : null;
          return (
            <li className="workflow-stage-dialog__source" key={source.source_id}>
              <div className="workflow-stage-dialog__source-heading">
                <strong title={source.filename}>{source.filename}</strong>
                {source.duplicate_content ? <span className="workflow-stage-dialog__tag">Duplicate content</span> : null}
              </div>
              <span className="workflow-stage-dialog__source-id">Source {source.source_id}</span>
              <dl className="workflow-stage-dialog__source-facts">
                <div><dt>Intake</dt><dd>{getSourceIntakeStatusLabel(source.intake_status)}</dd></div>
                <div><dt>Integrity</dt><dd>{getSourceIntegrityStatusLabel(source.integrity_status)}</dd></div>
                {stage === "canonical" && source.canonical_status ? (
                  <div><dt>Canonical Data</dt><dd>{getWorkflowStatusLabel(source.canonical_status)}</dd></div>
                ) : null}
                {source.latest_valid_version ? (
                  <div>
                    <dt>Latest valid Version</dt>
                    <dd>
                      Version {source.latest_valid_version.version_number} · {source.latest_valid_version.row_count.toLocaleString()} rows · {source.latest_valid_version.column_count} columns
                    </dd>
                  </div>
                ) : null}
              </dl>
              {job ? (
                <div className="workflow-stage-dialog__job">
                  {(() => {
                    const presentation = getJobPresentation(job);
                    return (
                      <>
                        <span>{stage === "intake" ? "Latest upload" : "Latest conversion"}: {presentation.summary}</span>
                        {job.state === "failed" ? <span>{presentation.failureMessage}</span> : null}
                        {job.error_category ? <span>Category: {getJobErrorCategoryLabel(job.error_category) ?? "unavailable"}</span> : null}
                      </>
                    );
                  })()}
                  <span className="workflow-stage-dialog__job-id">Job {job.job_id}</span>
                </div>
              ) : null}
              {stage === "canonical" && versionRoute && next?.route !== versionRoute ? (
                <Link className="workflow-stage-dialog__source-action" to={versionRoute}>
                  Open Dataset Version
                </Link>
              ) : null}
              {next ? (
                <Link className="workflow-stage-dialog__source-action" to={next.route}>
                  {next.label}
                </Link>
              ) : null}
            </li>
          );
        })}
      </ul>
    </>
  );
}

export function WorkflowStepper({
  workflow,
  projectId,
}: {
  workflow: WorkflowOut;
  projectId: string;
}) {
  const [selection, setSelection] = useState<{
    projectId: string;
    stage: WorkflowStageDetail["stage"];
  } | null>(null);
  const selectedStage = selection?.projectId === projectId ? selection.stage : null;
  const selected = workflow.stages.find((stage) => stage.stage === selectedStage) ?? null;

  return (
    <>
      <ol aria-label="Project workflow stages" className="workflow-stepper">
        {workflow.stages.map((stage) => (
          <li className="workflow-step" key={stage.stage}>
            <button
              aria-label={`${getWorkflowStageLabel(stage.stage)}, ${getWorkflowStatusLabel(stage.status)}`}
              aria-expanded={selectedStage === stage.stage}
              aria-haspopup="dialog"
              className="workflow-step__button"
              onClick={() => setSelection({ projectId, stage: stage.stage })}
              type="button"
            >
              <span className="workflow-step__name">{getWorkflowStageLabel(stage.stage)}</span>
              <span className={`workflow-step__status workflow-step__status--${getWorkflowStatusClass(stage.status)}`}>
                {getWorkflowStatusLabel(stage.status)}
              </span>
            </button>
          </li>
        ))}
      </ol>
      <ModalDialog
        className="workflow-stage-dialog"
        description={selected ? stageCopy[selected.stage].purpose : undefined}
        onClose={() => setSelection(null)}
        open={selected !== null}
        title={selected ? getWorkflowStageLabel(selected.stage) : "Workflow stage"}
      >
        {selected ? (
          <div className="workflow-stage-dialog__content">
            <p className="workflow-stage-dialog__status">
              <span className={`workflow-step__status workflow-step__status--${getWorkflowStatusClass(selected.status)}`}>
                {getWorkflowStatusLabel(selected.status)}
              </span>
            </p>
            <dl className="workflow-stage-dialog__definition">
              <div><dt>Input</dt><dd>{stageCopy[selected.stage].input}</dd></div>
              <div><dt>Output</dt><dd>{stageCopy[selected.stage].output}</dd></div>
              <div><dt>Readiness</dt><dd>{stageCopy[selected.stage].readiness}</dd></div>
            </dl>
            {Object.keys(selected.detail_counts ?? {}).length > 0 ? (
              <section aria-label="Project counts" className="workflow-stage-dialog__section">
                <h3>Project status</h3>
                <dl className="workflow-stage-dialog__counts">
                  {Object.entries(selected.detail_counts ?? {}).map(([key, count]) => (
                    <div key={key}><dt>{Object.prototype.hasOwnProperty.call(countLabels, key) ? countLabels[key] : "Other workflow count"}</dt><dd>{count.toLocaleString()}</dd></div>
                  ))}
                </dl>
              </section>
            ) : null}
            <section aria-label="Reasons this stage is incomplete" className="workflow-stage-dialog__section">
              <h3>Attention and next steps</h3>
              <ReasonSummary
                reasons={selected.reason_counts ?? []}
                stage={selected.stage}
                status={selected.status}
              />
              {selected.stage === "intake" || selected.stage === "canonical" ? (
                <>
                  <h3 className="workflow-stage-dialog__subheading">Sources</h3>
                  <SourceDetails sources={selected.source_details} projectId={projectId} stage={selected.stage} />
                  {selected.source_details_truncated ? (
                    <p className="workflow-stage-dialog__truncated">Showing the most recent 100 Sources. Open Sources to review the complete paginated list.</p>
                  ) : null}
                </>
              ) : null}
              {selected.next_action ? (
                <Link className="button button--secondary workflow-stage-dialog__action" to={selected.next_action.route} onClick={() => setSelection(null)}>
                  {selected.next_action.label}
                </Link>
              ) : selected.stage !== "intake" && selected.stage !== "canonical" ? (
                <p className="workflow-stage-dialog__clear">There is no operation to start from this stage yet.</p>
              ) : null}
            </section>
          </div>
        ) : null}
      </ModalDialog>
    </>
  );
}
