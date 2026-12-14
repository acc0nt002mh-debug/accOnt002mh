import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { ApiProblemError, getApiErrorMessage } from "../../api/errors";
import type { JobOut, SourceOut } from "../../api/contracts";
import { SourceTable } from "./SourceTable";
import { useCancelProjectJob, useCreateSourceConversion, useProjectJobs } from "./hooks";
import { DatasetVersionProgress } from "./DatasetVersionProgress";
import { getJobPresentation } from "./jobPresentation";

interface SourceConversionPanelProps {
  pid: string;
  datasetId?: string;
  sources: SourceOut[];
  disabled: boolean;
}

interface Operation {
  sourceId: string;
  datasetId: string;
  idempotencyKey: string;
}

const EMPTY_JOBS: JobOut[] = [];

function resultRoute(job: JobOut, pid: string): string | null {
  const result = job.result;
  if (!result || typeof result.dataset_id !== "string" || typeof result.dataset_version_id !== "string") {
    return null;
  }
  return `/p/${encodeURIComponent(pid)}/datasets/${encodeURIComponent(result.dataset_id)}/versions/${encodeURIComponent(result.dataset_version_id)}`;
}

export function SourceConversionPanel({ pid, datasetId, sources, disabled }: SourceConversionPanelProps) {
  const jobs = useProjectJobs(pid);
  const create = useCreateSourceConversion(pid);
  const cancel = useCancelProjectJob(pid);
  const [operation, setOperation] = useState<Operation | null>(null);
  const records = jobs.data?.items ?? EMPTY_JOBS;
  const reportedFailures = useRef(new Set<string>());

  useEffect(() => {
    for (const job of records) {
      if (job.state !== "failed" || job.kind !== "source_conversion" || reportedFailures.current.has(job.id)) {
        continue;
      }
      reportedFailures.current.add(job.id);
      console.error("[X-AgenticDB] Background conversion failed", {
        jobId: job.id,
        errorCode: job.error_code,
        failureStage: job.failure_stage,
        errorCategory: job.error_category,
      });
    }
  }, [records]);

  function start(sourceId: string) {
    if (!datasetId) return;
    const current = operation?.sourceId === sourceId && operation.datasetId === datasetId
      ? operation
      : { sourceId, datasetId, idempotencyKey: crypto.randomUUID() };
    setOperation(current);
    create.mutate(
      { did: datasetId, sid: sourceId, command: {}, idempotencyKey: current.idempotencyKey },
      { onSuccess: () => setOperation(null) },
    );
  }

  function jobFor(sourceId: string): JobOut | undefined {
    return records.find((item) => item.source_id === sourceId && item.dataset_id === datasetId && item.kind === "source_conversion");
  }

  function renderDatasetVersion(source: SourceOut) {
    if (source.status !== "stored") return <span>Unavailable until the Source is stored</span>;
    if (!datasetId) return <span>Select a Dataset to view or create its Versions</span>;
    const job = jobFor(source.id);
    if (!job) return <span>No recent conversion</span>;
    const versionPath = job.state === "succeeded" ? resultRoute(job, pid) : null;
    const presentation = getJobPresentation(job);
    return (
      <div className="source-conversion-state">
        <p className="source-conversion-state__line" role={job.state === "queued" || job.state === "running" || job.state === "cancel_requested" ? "status" : undefined}>
          {presentation.summary}
        </p>
        {job.state === "failed" ? (
          <p className="field__error source-conversion-state__message" role="alert">
            {presentation.failureMessage ?? "The conversion could not be completed."} The original Source is preserved.
          </p>
        ) : null}
        {job.state === "cancelled" ? <p className="source-conversion-state__message">Conversion cancelled. The original Source is preserved.</p> : null}
        {versionPath ? <Link to={versionPath}>Open Dataset Version</Link> : null}
        <DatasetVersionProgress key={job.id} pid={pid} sourceFormat={source.detected_format} job={job} />
      </div>
    );
  }

  function renderActions(source: SourceOut) {
    if (source.status !== "stored") return <span>—</span>;
    const job = jobFor(source.id);
    const active = job && ["queued", "running", "cancel_requested"].includes(job.state);
    const currentOperation = operation?.sourceId === source.id && operation.datasetId === datasetId;
    return (
      <div className="source-row-actions">
        {active ? (
          <button
            className="button button--secondary"
            disabled={job.state === "cancel_requested" || cancel.isPending}
            onClick={() => cancel.mutate(job.id)}
            type="button"
          >
            {job.state === "cancel_requested" ? "Cancellation requested" : "Cancel conversion"}
          </button>
        ) : (
          <button
            aria-busy={create.isPending && operation?.sourceId === source.id}
            className="button button--secondary"
            disabled={disabled || !datasetId || (create.isPending && currentOperation) || jobs.isPending}
            onClick={() => start(source.id)}
            type="button"
          >
            {!datasetId
              ? "Select a Dataset"
              : currentOperation && create.isError
              ? "Retry request"
              : job?.state === "succeeded"
                ? "Create new version"
                : job?.state === "failed" || job?.state === "cancelled"
                  ? "Retry conversion"
                  : "Create Dataset Version"}
          </button>
        )}
        {currentOperation && create.isError ? (
          <p className="field__error" role="alert">
            {getApiErrorMessage(create.error)} Retry keeps the same request key.
          </p>
        ) : null}
        {cancel.isError && job && cancel.variables === job.id ? (
          <p className="field__error" role="alert">Cancellation request failed: {getApiErrorMessage(cancel.error)}</p>
        ) : null}
      </div>
    );
  }

  if (jobs.isError) {
    return <p className="field__error" role="alert">Conversion jobs are unavailable: {getApiErrorMessage(jobs.error)}</p>;
  }

  return (
    <>
      {jobs.isPending ? <p className="query-loading" role="status">Loading Dataset Version status…</p> : null}
      <SourceTable sources={sources} renderDatasetVersion={renderDatasetVersion} renderActions={renderActions} />
      {create.isError && !(operation && operation.datasetId === datasetId && sources.some((source) => source.id === operation.sourceId)) ? (
        <p className="field__error" role="alert">{create.error instanceof ApiProblemError ? getApiErrorMessage(create.error) : getApiErrorMessage(create.error)}</p>
      ) : null}
    </>
  );
}
