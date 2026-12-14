import { useEffect, useRef, useState, type FormEvent } from "react";
import { getApiErrorMessage } from "../../api/errors";
import type { SourceOut } from "../../api/contracts";
import { useUploadProjectSource } from "./hooks";

interface SourceUploaderProps {
  pid: string;
  disabled?: boolean;
  maxUploadBytes?: number;
  selectedFile?: File | null;
  showFilePicker?: boolean;
  compact?: boolean;
  onUploaded?: (source: SourceOut) => void;
  onActivityChange?: (busy: boolean) => void;
}

export function SourceUploader({
  pid,
  disabled = false,
  maxUploadBytes,
  selectedFile,
  showFilePicker = true,
  compact = false,
  onUploaded,
  onActivityChange,
}: SourceUploaderProps) {
  const [localFile, setLocalFile] = useState<File | null>(null);
  const controlledFile = selectedFile !== undefined;
  const file = controlledFile ? selectedFile : localFile;
  const [progress, setProgress] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const upload = useUploadProjectSource(pid);
  const cancelled = upload.error instanceof DOMException && upload.error.name === "AbortError";
  const error = upload.error && !cancelled ? getApiErrorMessage(upload.error) : null;

  useEffect(() => () => controllerRef.current?.abort(), []);
  useEffect(() => {
    onActivityChange?.(upload.isPending);
    return () => onActivityChange?.(false);
  }, [onActivityChange, upload.isPending]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || disabled || upload.isPending) return;

    const controller = new AbortController();
    controllerRef.current = controller;
    setProgress(0);
    setNotice(null);
    upload.reset();
    upload.mutate(
      {
        file,
        signal: controller.signal,
        onProgress: (eventProgress) => {
          setProgress(
            eventProgress.total && eventProgress.total > 0
              ? Math.min(100, Math.round((eventProgress.loaded / eventProgress.total) * 100))
              : null,
          );
        },
      },
      {
        onSuccess: (source) => {
          setProgress(100);
          if (!controlledFile) {
            setLocalFile(null);
            if (inputRef.current) inputRef.current.value = "";
          }
          setNotice(`${source.original_name} was added to Sources.`);
          onUploaded?.(source);
        },
        onError: (cause) => {
          if (cause instanceof DOMException && cause.name === "AbortError") {
            setNotice("Upload cancelled. The original file remains on your device.");
          }
        },
        onSettled: () => {
          controllerRef.current = null;
        },
      },
    );
  }

  return (
    <section aria-label={compact ? "Direct source upload" : "Quick synchronous upload"} className={`source-uploader${compact ? " source-uploader--compact" : ""}`}>
      {!compact ? (
        <>
          <h2 id="source-uploader-title">Quick synchronous upload</h2>
          <p>Store a small unchanged original file in this Project{maxUploadBytes ? ` (up to ${maxUploadBytes.toLocaleString()} bytes).` : "."}</p>
        </>
      ) : null}
      <form className="source-uploader__form" onSubmit={submit}>
        {showFilePicker ? (
          <>
            <label className="field__label" htmlFor="source-file">Choose a source file</label>
            <input
              accept=".csv,.tsv,.ndjson,.jsonl,.parquet"
              className="field__input"
              disabled={disabled || upload.isPending}
              id="source-file"
              onChange={(event) => {
                setLocalFile(event.currentTarget.files?.[0] ?? null);
                setProgress(null);
                setNotice(null);
                upload.reset();
              }}
              ref={inputRef}
              type="file"
            />
          </>
        ) : null}
        <div className="source-uploader__actions">
          <button
            aria-busy={upload.isPending}
            className="button"
            disabled={disabled || !file || upload.isPending}
            type="submit"
          >
            {upload.isPending ? "Uploading..." : "Upload source"}
          </button>
          {upload.isPending ? (
            <button
              className="button button--secondary"
              onClick={() => controllerRef.current?.abort()}
              type="button"
            >
              Cancel upload
            </button>
          ) : null}
        </div>
      </form>
      {upload.isPending ? (
        <div className="source-uploader__progress" role="status" aria-live="polite">
          {progress === null ? (
            <p>Uploading source…</p>
          ) : (
            <>
              <label htmlFor="source-upload-progress">Upload progress: {progress}%</label>
              <progress id="source-upload-progress" max={100} value={progress} />
            </>
          )}
        </div>
      ) : null}
      {notice ? <p role="status">{notice}</p> : null}
      {cancelled && !notice ? <p role="status">Upload cancelled.</p> : null}
      {error ? <p className="field__error" role="alert">{error}</p> : null}
    </section>
  );
}
