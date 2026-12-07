import { useEffect, useRef, useState, type FormEvent } from "react";
import { getApiErrorMessage } from "../../api/errors";
import type { SourceOut } from "../../api/contracts";
import { useUploadProjectSource } from "./hooks";

interface SourceUploaderProps {
  pid: string;
  disabled?: boolean;
  onUploaded?: (source: SourceOut) => void;
}

export function SourceUploader({ pid, disabled = false, onUploaded }: SourceUploaderProps) {
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const upload = useUploadProjectSource(pid);
  const cancelled = upload.error instanceof DOMException && upload.error.name === "AbortError";
  const error = upload.error && !cancelled ? getApiErrorMessage(upload.error) : null;

  useEffect(() => () => controllerRef.current?.abort(), []);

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
          setFile(null);
          if (inputRef.current) inputRef.current.value = "";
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
    <section aria-labelledby="source-uploader-title" className="source-uploader">
      <h2 id="source-uploader-title">Upload a source</h2>
      <p>Store an unchanged original file in this Project.</p>
      <form className="source-uploader__form" onSubmit={submit}>
        <label className="field__label" htmlFor="source-file">
          Choose a source file
        </label>
        <input
          accept=".csv,.tsv,.ndjson,.jsonl,.parquet"
          className="field__input"
          disabled={disabled || upload.isPending}
          id="source-file"
          onChange={(event) => {
            setFile(event.currentTarget.files?.[0] ?? null);
            setProgress(null);
            setNotice(null);
            upload.reset();
          }}
          ref={inputRef}
          type="file"
        />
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
