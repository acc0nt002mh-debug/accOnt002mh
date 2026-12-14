import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  confirmDatasetVersionDeletion,
  getDatasetVersionDeletionOperation,
  previewDatasetVersionDeletion,
  retryDeletionCleanup,
} from "../../api/client";
import { ApiProblemError, getApiErrorMessage } from "../../api/errors";
import { queryKeys } from "../../api/queryKeys";
import type { DatasetVersionDeletionPreview, DeletionOperation } from "../../api/contracts";
import { ModalDialog } from "../../components/ModalDialog";

interface DatasetVersionDeletionProps {
  projectId: string;
  datasetId: string;
  versionId: string;
  versionNumber: number;
  onLogicalRemovalChange?: (removed: boolean) => void;
}

const LOGICALLY_REMOVED_STATES = new Set<DeletionOperation["state"]>([
  "cleanup_pending",
  "cleanup_failed",
  "completed",
]);

function isInProgress(state: DeletionOperation["state"] | undefined): boolean {
  return state === "protecting" || state === "cleanup_pending";
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes.toLocaleString()} bytes`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = -1;
  do {
    value /= 1024;
    unit += 1;
  } while (value >= 1024 && unit < units.length - 1);
  return `${value.toFixed(1)} ${units[unit]}`;
}

export function DatasetVersionDeletion({
  projectId,
  datasetId,
  versionId,
  versionNumber,
  onLogicalRemovalChange,
}: DatasetVersionDeletionProps) {
  const [dialogOpen, setDialogOpen] = useState(false);
  const [preview, setPreview] = useState<DatasetVersionDeletionPreview | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const operationKey = queryKeys.deletionOperationForVersion(projectId, datasetId, versionId);

  const previewMutation = useMutation({
    mutationFn: () => previewDatasetVersionDeletion(projectId, datasetId, versionId),
    onSuccess: (value) => {
      setPreview(value);
      setConfirmed(false);
    },
  });
  const operation = useQuery({
    queryKey: operationKey,
    queryFn: async ({ signal }) => {
      try {
        return await getDatasetVersionDeletionOperation(projectId, datasetId, versionId, signal);
      } catch (error) {
        if (error instanceof ApiProblemError && error.status === 404) return null;
        throw error;
      }
    },
    enabled: Boolean(projectId && datasetId && versionId),
    retry: (_failureCount, error) => !(error instanceof ApiProblemError && error.status === 404),
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      return isInProgress(state) ? 1000 : false;
    },
  });
  const confirmMutation = useMutation({
    mutationFn: () => {
      if (!preview) throw new Error("Create a fresh deletion preview before confirming.");
      return confirmDatasetVersionDeletion(projectId, preview.preview_id, {
        preview_id: preview.preview_id,
        impact_digest: preview.impact_digest,
        explicit_confirmation: true,
      });
    },
    onSuccess: (value) => {
      setDialogOpen(false);
      setPreview(null);
      queryClient.setQueryData(operationKey, value);
    },
  });
  const retryMutation = useMutation({
    mutationFn: () => {
      if (!operation.data) throw new Error("There is no recoverable deletion operation.");
      return retryDeletionCleanup(projectId, operation.data.operation_id);
    },
    onSuccess: (value) => {
      queryClient.setQueryData(operationKey, value);
      void operation.refetch();
    },
  });

  const logicallyRemoved = Boolean(
    operation.data && LOGICALLY_REMOVED_STATES.has(operation.data.state),
  );

  useEffect(() => {
    onLogicalRemovalChange?.(logicallyRemoved);
  }, [logicallyRemoved, onLogicalRemovalChange]);

  useEffect(() => {
    if (!logicallyRemoved) return;
    queryClient.removeQueries({
      queryKey: queryKeys.datasetVersion(projectId, datasetId, versionId),
      exact: true,
    });
    queryClient.removeQueries({
      queryKey: queryKeys.datasetVersionWorkflow(projectId, datasetId, versionId),
      exact: true,
    });
    void Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.datasetVersions(projectId, datasetId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projectDataset(projectId, datasetId), exact: true }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projectDatasets(projectId), exact: true }),
      queryClient.invalidateQueries({ queryKey: queryKeys.project(projectId), exact: true }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projectWorkflow(projectId), exact: true }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projectSources(projectId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projectJobs(projectId), exact: true }),
    ]);
  }, [datasetId, logicallyRemoved, projectId, queryClient, versionId]);

  useEffect(() => {
    if (operation.data?.state !== "completed") return;
    const timeout = window.setTimeout(() => {
      navigate(`/p/${encodeURIComponent(projectId)}/datasets/${encodeURIComponent(datasetId)}`, {
        replace: true,
      });
    }, 1600);
    return () => window.clearTimeout(timeout);
  }, [datasetId, navigate, operation.data?.state, projectId]);

  function openPreview() {
    setPreview(null);
    previewMutation.reset();
    setConfirmed(false);
    setDialogOpen(true);
    previewMutation.mutate();
  }

  function closeDialog() {
    if (previewMutation.isPending || confirmMutation.isPending) return;
    setDialogOpen(false);
  }

  if (operation.isPending && !operation.data) {
    return <section aria-label="Dataset Version deletion" className="deletion-status" role="status">Checking deletion status…</section>;
  }

  if (operation.isError) {
    return (
      <section aria-label="Dataset Version deletion" className="deletion-status" aria-live="polite">
        <p role="alert">Deletion status could not be checked: {getApiErrorMessage(operation.error)}</p>
        <button className="button" onClick={() => void operation.refetch()} type="button">Check again</button>
      </section>
    );
  }

  if (logicallyRemoved && operation.data) {
    const statusText = operation.data.state === "completed"
      ? "Dataset Version deletion and eligible artifact cleanup are complete."
      : operation.data.state === "cleanup_failed"
        ? operation.data.failure_code === "ORPHAN_REVIEW_REQUIRED"
          ? "The Version is removed. Unreferenced artifact files need explicit review before cleanup."
          : "Dataset Version records were removed, but file cleanup needs a retry."
        : "Dataset Version records were removed. Artifact file cleanup is still in progress.";
    return (
      <section aria-label="Dataset Version deletion" className="deletion-status" aria-live="polite">
        <div className="deletion-status__header">
          <div>
            <h2>{operation.data.state === "completed" ? "Deletion complete" : "Version removed"}</h2>
            <p role="status">{statusText}</p>
          </div>
          {operation.data.state === "cleanup_failed" && operation.data.failure_code !== "ORPHAN_REVIEW_REQUIRED" ? (
            <button className="button" disabled={retryMutation.isPending} onClick={() => retryMutation.mutate()} type="button">
              {retryMutation.isPending ? "Retrying…" : "Retry file cleanup"}
            </button>
          ) : null}
        </div>
        <dl className="deletion-status__counts">
          <div><dt>Files remaining</dt><dd>{operation.data.files_pending}</dd></div>
          <div><dt>Files removed</dt><dd>{operation.data.files_cleaned}</dd></div>
          <div><dt>Shared files kept</dt><dd>{operation.data.files_preserved}</dd></div>
        </dl>
        {retryMutation.isError ? <p className="field__error" role="alert">Retry unavailable: {getApiErrorMessage(retryMutation.error)}</p> : null}
        {operation.data.state === "completed" ? (
          <p className="deletion-status__navigation">Returning to Dataset history…</p>
        ) : (
          <Link to={`/p/${encodeURIComponent(projectId)}/datasets/${encodeURIComponent(datasetId)}`}>
            Back to Dataset history
          </Link>
        )}
      </section>
    );
  }

  if (operation.data) {
    return (
      <section aria-label="Dataset Version deletion" className="deletion-status" aria-live="polite">
        <h2>Deletion in progress</h2>
        <p role="status">
          {operation.data.state === "protecting"
            ? "Waiting for the current conversion writer to stop safely."
            : "Preparing the permanent removal."}
        </p>
        <p>Cleanup status: {operation.data.stage.replaceAll("_", " ")}.</p>
      </section>
    );
  }

  return (
    <>
      <section aria-labelledby="delete-version-title" className="dataset-version-delete">
        <div>
          <h2 id="delete-version-title">Permanent deletion</h2>
          <p>Remove this Dataset Version and its exclusive derived records. The Source, Dataset, and other Versions remain.</p>
        </div>
        <button className="button button--danger" disabled={versionNumber < 1} onClick={openPreview} type="button">
          Delete Version {versionNumber || ""}
        </button>
      </section>
      <ModalDialog
        title="Permanently delete Dataset Version?"
        description="Review the exact impact before confirming. The original Source, parent Dataset, and other Versions will remain."
        open={dialogOpen}
        onClose={closeDialog}
        closeDisabled={previewMutation.isPending || confirmMutation.isPending}
        className="deletion-dialog"
        footer={preview ? (
          <>
            <button className="button button--secondary" disabled={confirmMutation.isPending} onClick={closeDialog} type="button">Cancel</button>
            <button
              className="button button--danger"
              disabled={!confirmed || confirmMutation.isPending}
              onClick={() => confirmMutation.mutate()}
              type="button"
            >
              {confirmMutation.isPending ? "Protecting Version…" : "Permanently delete Version"}
            </button>
          </>
        ) : undefined}
      >
        {previewMutation.isPending ? <p role="status">Calculating deletion impact…</p> : null}
        {previewMutation.isError ? (
          <div role="alert" className="deletion-dialog__error">
            <p>Deletion preview unavailable: {getApiErrorMessage(previewMutation.error)}</p>
            <button className="button" onClick={() => previewMutation.mutate()} type="button">Retry preview</button>
          </div>
        ) : null}
        {confirmMutation.isError ? <p role="alert" className="field__error">Deletion could not be confirmed: {getApiErrorMessage(confirmMutation.error)}</p> : null}
        {preview ? (
          <>
            <dl className="deletion-impact">
              <div><dt>Dataset</dt><dd>{preview.dataset_name}</dd></div>
              <div><dt>Version</dt><dd>{preview.version_number}</dd></div>
              <div><dt>Conversion Jobs</dt><dd>{preview.impact.jobs}</dd></div>
              <div><dt>Job Events</dt><dd>{preview.impact.job_events}</dd></div>
              <div><dt>Profiles and Contexts</dt><dd>{preview.impact.profiles + preview.impact.contexts}</dd></div>
              <div><dt>Exclusive Artifacts</dt><dd>{preview.impact.artifacts}</dd></div>
              <div><dt>Owned artifact files</dt><dd>{preview.impact.owned_files}</dd></div>
              <div><dt>Estimated reclaimable size</dt><dd>{formatBytes(preview.impact.estimated_bytes)}</dd></div>
              <div><dt>Shared artifacts preserved</dt><dd>{preview.impact.shared_artifacts_preserved}</dd></div>
              <div><dt>Shared or Source files preserved</dt><dd>{preview.impact.shared_files_preserved}</dd></div>
            </dl>
            <label className="deletion-confirmation">
              <input checked={confirmed} onChange={(event) => setConfirmed(event.currentTarget.checked)} type="checkbox" />
              <span>I understand this permanently deletes this Version and cannot be undone.</span>
            </label>
            <p className="deletion-dialog__expiry">Preview expires {new Date(preview.expires_at).toLocaleTimeString()}.</p>
          </>
        ) : null}
      </ModalDialog>
    </>
  );
}
