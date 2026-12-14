import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { getApiErrorMessage } from "../../api/errors";
import { projectJobEventsUrl } from "../../api/client";
import { queryKeys } from "../../api/queryKeys";
import { syncTerminalJob } from "../../api/querySync";
import type { JobOut, UploadSessionOut } from "../../api/contracts";
import {
  useCancelProjectUploadSession,
  useCreateProjectUploadSession,
  useFinalizeProjectUploadSession,
  useProjectJobs,
  useProjectUploadSession,
  usePutProjectUploadChunk,
} from "./hooks";

interface LargeSourceUploaderProps {
  pid: string;
  disabled?: boolean;
  selectedFile?: File | null;
  showFilePicker?: boolean;
  compact?: boolean;
  onActivityChange?: (busy: boolean) => void;
}

interface SavedUpload {
  idempotencyKey: string;
  sessionId: string | null;
  originalName: string;
  expectedSizeBytes: number;
  jobId: string | null;
}

interface LiveAssemblyState {
  jobId: string;
  state: JobOut["state"];
  stage: JobOut["progress"]["stage"];
  phase: JobOut["phase"];
  completed: number;
  total: number;
  unit: JobOut["progress"]["unit"];
}

function storageKey(pid: string): string {
  return `xadb:resumable-upload:${pid}`;
}

function newIdempotencyKey(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function parseSavedUpload(raw: string | null): SavedUpload | null {
  if (!raw) return null;
  try {
    const value: unknown = JSON.parse(raw);
    if (
      typeof value === "object" && value !== null &&
      "idempotencyKey" in value && typeof value.idempotencyKey === "string" &&
      "sessionId" in value && (typeof value.sessionId === "string" || value.sessionId === null) &&
      "originalName" in value && typeof value.originalName === "string" &&
      "expectedSizeBytes" in value && typeof value.expectedSizeBytes === "number" &&
      "jobId" in value && (typeof value.jobId === "string" || value.jobId === null)
    ) {
      return value as SavedUpload;
    }
  } catch {
    return null;
  }
  return null;
}

async function sha256(buffer: ArrayBuffer): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function parseEventData(value: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(value);
    return typeof parsed === "object" && parsed !== null ? parsed as Record<string, unknown> : null;
  } catch {
    return null;
  }
}

export function LargeSourceUploader({
  pid,
  disabled = false,
  selectedFile,
  showFilePicker = true,
  compact = false,
  onActivityChange,
}: LargeSourceUploaderProps) {
  const queryClient = useQueryClient();
  const createSession = useCreateProjectUploadSession(pid);
  const putChunk = usePutProjectUploadChunk(pid);
  const finalizeSession = useFinalizeProjectUploadSession(pid);
  const cancelSession = useCancelProjectUploadSession(pid);
  const jobs = useProjectJobs(pid);
  const [localFile, setLocalFile] = useState<File | null>(null);
  const file = selectedFile === undefined ? localFile : selectedFile;
  const [saved, setSaved] = useState<SavedUpload | null>(() =>
    typeof window === "undefined" ? null : parseSavedUpload(window.localStorage.getItem(storageKey(pid))),
  );
  const [session, setSession] = useState<UploadSessionOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [progressBytes, setProgressBytes] = useState(0);
  const [sendingIndex, setSendingIndex] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [liveAssembly, setLiveAssembly] = useState<LiveAssemblyState | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const cancelRequested = useRef(false);
  const unmounted = useRef(false);
  const uploadJob = useMemo(
    () => jobs.data?.items.find((job) => job.id === saved?.jobId) ?? null,
    [jobs.data?.items, saved?.jobId],
  );
  const uploadJobRef = useRef(uploadJob);
  const uploadJobId = uploadJob?.id;
  const uploadJobState = uploadJob?.state;
  const uploadSessionQuery = useProjectUploadSession(
    pid,
    saved?.sessionId ?? "",
    Boolean(saved?.sessionId) && !busy,
  );
  const loadingSaved = Boolean(saved?.sessionId) && uploadSessionQuery.isPending;
  const assemblyState = liveAssembly && liveAssembly.jobId === uploadJob?.id
    ? liveAssembly.state
    : uploadJob?.state;
  const sourceReady = session?.state === "completed" || assemblyState === "succeeded";
  const terminalSync = useRef(new Set<string>());

  useEffect(() => {
    uploadJobRef.current = uploadJob;
  }, [uploadJob]);

  const persist = useCallback((value: SavedUpload | null) => {
    setSaved(value);
    if (value) window.localStorage.setItem(storageKey(pid), JSON.stringify(value));
    else window.localStorage.removeItem(storageKey(pid));
  }, [pid]);

  useEffect(() => {
    const current = uploadSessionQuery.data;
    if (!current || busy) return;
    setSession(current);
    setProgressBytes(current.received_bytes);
    if (current.job_id && saved?.jobId !== current.job_id && saved) {
      persist({ ...saved, jobId: current.job_id });
    }
    if (current.state === "completed") persist(null);
    if (current.project_id !== pid) setError("The saved upload belongs to a different Project.");
  }, [busy, pid, persist, saved, uploadSessionQuery.data]);

  useEffect(() => {
    if (!busy && uploadSessionQuery.isError) {
      setError(`Saved upload status is unavailable: ${getApiErrorMessage(uploadSessionQuery.error)}`);
    }
  }, [busy, uploadSessionQuery.error, uploadSessionQuery.isError]);

  useEffect(() => {
    unmounted.current = false;
    return () => {
      unmounted.current = true;
      controllerRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (session?.state === "completed") {
      void queryClient.invalidateQueries({ queryKey: queryKeys.projectSources(pid) });
    }
  }, [pid, queryClient, session?.state]);

  useEffect(() => {
    if (uploadJob?.state === "succeeded") {
      window.localStorage.removeItem(storageKey(pid));
      void queryClient.invalidateQueries({ queryKey: queryKeys.projectSources(pid) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.project(pid), exact: true });
      if (saved?.sessionId) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.projectUploadSession(pid, saved.sessionId) });
      }
    }
  }, [pid, queryClient, saved?.sessionId, uploadJob?.state]);

  useEffect(() => {
    if (!uploadJobId || !uploadJobState || !["queued", "running", "cancel_requested"].includes(uploadJobState)) return;
    const jobId = uploadJobId;
    if (typeof EventSource === "undefined") return;
    const stream = new EventSource(projectJobEventsUrl(pid, jobId));
    const terminal = (state: JobOut["state"]) => {
      const currentJob = uploadJobRef.current;
      if (!currentJob || currentJob.id !== jobId) return;
      setLiveAssembly((current) => ({
        jobId,
        state,
        stage: current?.jobId === jobId ? current.stage : currentJob.progress.stage,
        phase: current?.jobId === jobId ? current.phase : currentJob.phase,
        completed: current?.jobId === jobId ? current.completed : currentJob.progress.completed,
        total: current?.jobId === jobId ? current.total : currentJob.progress.total,
        unit: current?.jobId === jobId ? current.unit : currentJob.progress.unit,
      }));
      if (!terminalSync.current.has(jobId)) {
        terminalSync.current.add(jobId);
        void syncTerminalJob(queryClient, pid, { ...currentJob, state });
        if (saved?.sessionId) {
          void queryClient.invalidateQueries({ queryKey: queryKeys.projectUploadSession(pid, saved.sessionId) });
        }
      }
      stream.close();
    };
    stream.addEventListener("snapshot", (raw) => {
      const body = parseEventData((raw as MessageEvent<string>).data);
      if (!body || body.id !== jobId) return;
      const progress = typeof body.progress === "object" && body.progress !== null
        ? body.progress as Record<string, unknown>
        : {};
      const currentJob = uploadJobRef.current;
      if (!currentJob || currentJob.id !== jobId) return;
      const state = body.state;
      if (state === "succeeded" || state === "failed" || state === "cancelled") {
        terminal(state);
        return;
      }
      if (["queued", "running", "cancel_requested"].includes(String(state))) {
        setLiveAssembly({
          jobId,
          state: state as JobOut["state"],
          stage: typeof progress.stage === "string" ? progress.stage as JobOut["progress"]["stage"] : currentJob.progress.stage,
          phase: typeof body.phase === "string" ? body.phase as JobOut["phase"] : currentJob.phase,
          completed: typeof progress.completed === "number" ? progress.completed : 0,
          total: typeof progress.total === "number" ? progress.total : 0,
          unit: typeof progress.unit === "string" ? progress.unit as JobOut["progress"]["unit"] : currentJob.progress.unit,
        });
      }
    });
    stream.addEventListener("job.progress", (raw) => {
      const body = parseEventData((raw as MessageEvent<string>).data);
      const payload = body?.payload;
      if (typeof payload !== "object" || payload === null) return;
      const progress = payload as Record<string, unknown>;
      const currentJob = uploadJobRef.current;
      if (!currentJob || currentJob.id !== jobId) return;
      setLiveAssembly((current) => ({
        jobId,
        state: "running",
        stage: typeof progress.stage === "string" ? progress.stage as JobOut["progress"]["stage"] : current?.stage ?? currentJob.progress.stage,
        phase: typeof progress.phase === "string" ? progress.phase as JobOut["phase"] : current?.phase ?? currentJob.phase,
        completed: typeof progress.completed === "number" ? progress.completed : current?.completed ?? currentJob.progress.completed,
        total: typeof progress.total === "number" ? progress.total : current?.total ?? currentJob.progress.total,
        unit: typeof progress.unit === "string" ? progress.unit as JobOut["progress"]["unit"] : current?.unit ?? currentJob.progress.unit,
      }));
    });
    stream.addEventListener("job.succeeded", () => terminal("succeeded"));
    stream.addEventListener("job.failed", () => terminal("failed"));
    stream.addEventListener("job.cancelled", () => terminal("cancelled"));
    return () => stream.close();
  }, [pid, queryClient, saved?.sessionId, uploadJobId, uploadJobState]);

  useEffect(() => {
    if (!uploadJob || !["succeeded", "failed", "cancelled"].includes(uploadJob.state)) return;
    if (terminalSync.current.has(uploadJob.id)) return;
    terminalSync.current.add(uploadJob.id);
    void syncTerminalJob(queryClient, pid, uploadJob);
    if (saved?.sessionId) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.projectUploadSession(pid, saved.sessionId) });
    }
  }, [pid, queryClient, saved?.sessionId, uploadJob]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || disabled || busy) return;
    setError(null);
    setNotice(null);
    const completedOperation = sourceReady;
    const currentSaved = completedOperation ? null : saved;
    if (completedOperation) persist(null);
    if (currentSaved?.sessionId && (
      currentSaved.originalName !== file.name || currentSaved.expectedSizeBytes !== file.size
    )) {
      setError("Select the same file name and size to resume this upload, or cancel the saved session first.");
      return;
    }

    let operation = currentSaved;
    if (!operation || (operation.sessionId === null && (
      operation.originalName !== file.name || operation.expectedSizeBytes !== file.size
    ))) {
      operation = {
        idempotencyKey: newIdempotencyKey(),
        sessionId: null,
        originalName: file.name,
        expectedSizeBytes: file.size,
        jobId: null,
      };
      persist(operation);
    }

    const controller = new AbortController();
    controllerRef.current = controller;
    cancelRequested.current = false;
    setBusy(true);
    try {
      let activeSession = session;
      if (!activeSession || activeSession.id !== operation.sessionId) {
        activeSession = await createSession.mutateAsync({
          idempotencyKey: operation.idempotencyKey,
          command: { original_name: file.name, expected_size_bytes: file.size },
        });
        operation = { ...operation, sessionId: activeSession.id };
        persist(operation);
        setSession(activeSession);
        queryClient.setQueryData(queryKeys.projectUploadSession(pid, activeSession.id), activeSession);
      }
      if (activeSession.state !== "active") {
        setError(`This upload is ${activeSession.state.replaceAll("_", " ")} and cannot accept more chunks.`);
        return;
      }

      const accepted = new Map(activeSession.received_chunks.map((chunk) => [chunk.index, chunk.sha256]));
      const count = activeSession.chunk_count;
      let acknowledgedBytes = activeSession.received_bytes;
      setProgressBytes(acknowledgedBytes);
      for (let index = 0; index < count; index += 1) {
        if (cancelRequested.current || controller.signal.aborted) throw new DOMException("Cancelled", "AbortError");
        const start = index * activeSession.chunk_size_bytes;
        const end = Math.min(file.size, start + activeSession.chunk_size_bytes);
        const buffer = await file.slice(start, end).arrayBuffer();
        if (cancelRequested.current || controller.signal.aborted) throw new DOMException("Cancelled", "AbortError");
        const chunkHash = await sha256(buffer);
        if (cancelRequested.current || controller.signal.aborted) throw new DOMException("Cancelled", "AbortError");
        const previousHash = accepted.get(index);
        if (previousHash) {
          if (previousHash !== chunkHash) {
            throw new Error("The selected file does not match the already accepted upload chunks.");
          }
          continue;
        }
        setSendingIndex(index);
        const update = await putChunk.mutateAsync({
          uid: activeSession.id,
          index,
          body: buffer,
          chunkSha256: chunkHash,
          signal: controller.signal,
        });
        acknowledgedBytes = update.received_bytes;
        setProgressBytes(acknowledgedBytes);
        activeSession = update;
        setSession(update);
        queryClient.setQueryData(queryKeys.projectUploadSession(pid, update.id), update);
        accepted.set(index, chunkHash);
      }

      setSendingIndex(null);
      const job = await finalizeSession.mutateAsync(activeSession.id);
      operation = { ...operation, jobId: job.id };
      persist(operation);
      const finalizingSession = { ...activeSession, state: "finalizing" as const, job_id: job.id };
      setSession(finalizingSession);
      queryClient.setQueryData(queryKeys.projectUploadSession(pid, activeSession.id), finalizingSession);
      setNotice("File transfer completed. Your Source is now being finalized.");
      void queryClient.invalidateQueries({ queryKey: queryKeys.projectJobs(pid) });
    } catch (cause) {
      if (cancelRequested.current && operation?.sessionId) {
        try {
          const cancelled = await cancelSession.mutateAsync(operation.sessionId);
          setSession(cancelled);
          queryClient.setQueryData(queryKeys.projectUploadSession(pid, cancelled.id), cancelled);
          persist(null);
          setNotice("Upload cancelled. No incomplete Source was published.");
          void queryClient.invalidateQueries({ queryKey: queryKeys.projectSources(pid) });
        } catch (cancelError) {
          setError(`Upload cancellation could not be confirmed: ${getApiErrorMessage(cancelError)}`);
        }
      } else if (cancelRequested.current) {
        setNotice("Transfer stopped before the session response arrived. Retry the same file to reconcile the same request.");
      } else if (!cancelRequested.current && !(cause instanceof DOMException && cause.name === "AbortError")) {
        setError(getApiErrorMessage(cause));
      }
    } finally {
      controllerRef.current = null;
      if (!unmounted.current) {
        setBusy(false);
        setSendingIndex(null);
      }
    }
  }

  async function cancelSavedSession() {
    if (!saved?.sessionId) {
      setError("There is no server upload session to cancel yet. Retry the same selection to reconcile it.");
      return;
    }
    setError(null);
    try {
      const cancelled = await cancelSession.mutateAsync(saved.sessionId);
      setSession(cancelled);
      queryClient.setQueryData(queryKeys.projectUploadSession(pid, cancelled.id), cancelled);
      persist(null);
      setNotice("Upload session cancelled. Its incomplete chunks were removed.");
    } catch (cause) {
      setError(`Upload session cancellation failed: ${getApiErrorMessage(cause)}`);
    }
  }

  function forgetTerminalSession() {
    persist(null);
    setSession(null);
    setProgressBytes(0);
    setNotice("The terminal upload record remains in Sources; a new upload operation can now start.");
    setError(null);
  }

  function cancelActiveTransfer() {
    cancelRequested.current = true;
    controllerRef.current?.abort();
  }

  const busyJob = assemblyState && ["queued", "running", "cancel_requested"].includes(assemblyState);
  const assemblyProgress = liveAssembly && liveAssembly.jobId === uploadJob?.id
    ? liveAssembly
    : uploadJob
      ? { ...uploadJob.progress, state: uploadJob.state, phase: uploadJob.phase }
      : null;
  const finalizing = !sourceReady && !["failed", "cancelled"].includes(assemblyState ?? "") &&
    (session?.state === "finalizing" || Boolean(saved?.jobId));
  useEffect(() => {
    onActivityChange?.(busy || Boolean(busyJob));
    return () => onActivityChange?.(false);
  }, [busy, busyJob, onActivityChange]);

  return (
    <section aria-label={compact ? "Resumable source upload" : "Resumable large-file upload"} className={`source-uploader large-source-uploader${compact ? " source-uploader--compact" : ""}`}>
      {!compact ? (
        <>
          <h2 id="large-source-uploader-title">Resumable large-file upload</h2>
          <p>Uploads sequential chunks, verifies each chunk, and preserves the original file. The backend enforces the maximum.</p>
        </>
      ) : null}
      <form className="source-uploader__form" onSubmit={(event) => void submit(event)}>
        {showFilePicker ? (
          <>
            <label className="field__label" htmlFor="large-source-file">Choose a file for resumable upload</label>
            <input
              accept=".csv,.tsv,.ndjson,.jsonl,.parquet"
              className="field__input"
              disabled={disabled || busy}
              id="large-source-file"
              onChange={(event) => {
                setLocalFile(event.currentTarget.files?.[0] ?? null);
                setError(null);
                setNotice(null);
              }}
              type="file"
            />
          </>
        ) : null}
        <div className="source-uploader__actions">
          <button className="button" disabled={disabled || !file || busy || loadingSaved || sourceReady} type="submit">
            {busy
              ? "Uploading…"
              : saved?.sessionId && !sourceReady
                ? "Resume upload"
                : compact
                  ? "Upload source"
                  : "Start resumable upload"}
          </button>
          {busy ? <button className="button button--secondary" onClick={cancelActiveTransfer} type="button">Cancel upload</button> : null}
          {!busy && saved?.sessionId && (session?.state === "active" || session?.state === "finalizing") ? (
            <button className="button button--secondary" disabled={cancelSession.isPending} onClick={() => void cancelSavedSession()} type="button">
              Cancel saved session
            </button>
          ) : null}
          {!busy && saved?.sessionId && ["completed", "cancelled", "failed", "expired"].includes(session?.state ?? "") ? (
            <button className="button button--secondary" onClick={forgetTerminalSession} type="button">
              Forget saved upload
            </button>
          ) : null}
        </div>
      </form>
      {loadingSaved ? <p className="query-loading" role="status">Checking for a resumable upload…</p> : null}
      {busy ? (
        <div className="source-uploader__progress" role="status" aria-live="polite">
          <label htmlFor="large-source-upload-progress">
            Confirmed {progressBytes.toLocaleString()} of {file?.size.toLocaleString() ?? 0} bytes
            {sendingIndex === null ? "" : ` · sending chunk ${sendingIndex + 1}`}
          </label>
          <progress id="large-source-upload-progress" max={file?.size || 1} value={progressBytes} />
        </div>
      ) : null}
      {saved?.sessionId && !busy && !sourceReady ? (
        <p role="status">
          Saved upload: {saved.originalName} ({saved.expectedSizeBytes.toLocaleString()} bytes); {session?.received_chunks.length ?? 0} of {session?.chunk_count ?? 0} chunk{session?.chunk_count === 1 ? "" : "s"} accepted.
          {session && ["cancelled", "failed", "expired"].includes(session.state) ? ` Session ${session.state}.` : ""}
        </p>
      ) : null}
      {finalizing ? (
        <p role="status">
          {notice ?? "File transfer completed. Your Source is now being finalized."}
        </p>
      ) : null}
      {busyJob && assemblyProgress ? (
        <p role="status">
          Source finalization · {assemblyProgress.state.replaceAll("_", " ")} · {assemblyProgress.phase?.replaceAll("_", " ") ?? assemblyProgress.stage.replaceAll("_", " ")}
          {assemblyProgress.total > 0 ? ` · ${assemblyProgress.completed.toLocaleString()} of ${assemblyProgress.total.toLocaleString()} ${assemblyProgress.unit}` : ""}
        </p>
      ) : finalizing && !uploadJob ? <p role="status">Source finalization status is syncing…</p> : null}
      {uploadJob?.state === "failed" ? <p className="field__error" role="alert">Source assembly failed ({uploadJob.error_code ?? "UNKNOWN_ERROR"}).</p> : null}
      {assemblyState === "cancelled" ? <p role="status">Source finalization was cancelled. The original Source remains available in the intake history.</p> : null}
      {notice && !finalizing && !sourceReady ? <p role="status">{notice}</p> : null}
      {sourceReady ? (
        <p role="status"><strong>Source ready.</strong> Create a Dataset Version from the Sources list when you’re ready; upload does not start conversion.</p>
      ) : null}
      {error ? <p className="field__error" role="alert">{error}</p> : null}
    </section>
  );
}
