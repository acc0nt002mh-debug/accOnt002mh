import { useCallback, useRef, useState } from "react";
import type { ImportRoot, SourceOut } from "../../api/contracts";
import { ModalDialog } from "../../components/ModalDialog";
import { ImportPathDialog } from "./ImportPathDialog";
import { LargeSourceUploader } from "./LargeSourceUploader";
import { SourceUploader } from "./SourceUploader";

interface SourceIntakeDialogProps {
  pid: string;
  open: boolean;
  onClose: () => void;
  disabled: boolean;
  maxUploadBytes?: number;
  limitsError?: string;
  roots: ImportRoot[];
  onActivityChange: (kind: "quick" | "resumable", busy: boolean) => void;
}

function formatBytes(value: number): string {
  if (value < 1024) return `${value.toLocaleString()} bytes`;
  const units = ["KB", "MB", "GB", "TB"];
  let size = value;
  let unit = -1;
  do {
    size /= 1024;
    unit += 1;
  } while (size >= 1024 && unit < units.length - 1);
  return `${size.toFixed(size < 10 ? 1 : 0)} ${units[unit]}`;
}

export function SourceIntakeDialog({
  pid,
  open,
  onClose,
  disabled,
  maxUploadBytes,
  limitsError,
  roots,
  onActivityChange,
}: SourceIntakeDialogProps) {
  const [file, setFile] = useState<File | null>(null);
  const [selectionKey, setSelectionKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const resumable = file !== null && maxUploadBytes !== undefined && file.size > maxUploadBytes;

  function requestClose() {
    if (busy) return;
    setFile(null);
    setNotice(null);
    if (inputRef.current) inputRef.current.value = "";
    onClose();
  }

  function handleUploadSuccess(source: SourceOut) {
    setFile(null);
    if (inputRef.current) inputRef.current.value = "";
    setNotice(`${source.original_name} was added to Sources. Integrity status is shown separately.`);
  }

  const reportDirectActivity = useCallback((active: boolean) => {
    setBusy(active);
    onActivityChange("quick", active);
  }, [onActivityChange]);
  const reportResumableActivity = useCallback((active: boolean) => {
    setBusy(active);
    onActivityChange("resumable", active);
  }, [onActivityChange]);

  return (
    <ModalDialog
      className="source-intake-dialog"
      closeDisabled={busy}
      description="Each file becomes its own Source. Select one file at a time."
      id="add-sources"
      open={open}
      onClose={requestClose}
      title="Add sources"
      footer={(
        <button className="button button--secondary" disabled={busy} onClick={requestClose} type="button">
          Close
        </button>
      )}
    >
      <label className="field__label" htmlFor="source-intake-file">Choose a source file</label>
      <input
        accept=".csv,.tsv,.ndjson,.jsonl,.parquet"
        className="field__input"
        disabled={disabled || busy}
        id="source-intake-file"
        onChange={(event) => {
          setFile(event.currentTarget.files?.[0] ?? null);
          setNotice(null);
          setSelectionKey((key) => key + 1);
        }}
        ref={inputRef}
        type="file"
      />
      {maxUploadBytes === undefined && !limitsError ? (
        <p className="query-loading" role="status">Checking upload limits…</p>
      ) : null}
      {limitsError ? <p className="field__error" role="alert">Upload limits are unavailable: {limitsError}</p> : null}
      {maxUploadBytes !== undefined ? (
        <p className="source-intake-dialog__note">
          Files up to {formatBytes(maxUploadBytes)} use direct upload. Larger files use resumable upload; the backend enforces its configured maximum.
        </p>
      ) : null}
      {file && maxUploadBytes !== undefined ? (
        <p className="source-intake-dialog__selection" role="status">
          {file.name} · {formatBytes(file.size)} · {resumable ? "Resumable upload" : "Direct upload"}
        </p>
      ) : null}
      {file && maxUploadBytes !== undefined ? (
        resumable ? (
          <LargeSourceUploader
            key={`${pid}-resumable-${selectionKey}`}
            compact
            disabled={disabled}
            onActivityChange={reportResumableActivity}
            pid={pid}
            selectedFile={file}
            showFilePicker={false}
          />
        ) : (
          <SourceUploader
            key={`${pid}-direct-${selectionKey}`}
            compact
            disabled={disabled}
            maxUploadBytes={maxUploadBytes}
            onActivityChange={reportDirectActivity}
            onUploaded={handleUploadSuccess}
            pid={pid}
            selectedFile={file}
            showFilePicker={false}
          />
        )
      ) : null}
      {notice ? <p className="source-intake-dialog__notice" role="status">{notice}</p> : null}
      {roots.length > 0 ? (
        <div className="source-intake-dialog__import">
          <ImportPathDialog pid={pid} roots={roots} disabled={disabled || busy} />
        </div>
      ) : null}
    </ModalDialog>
  );
}
