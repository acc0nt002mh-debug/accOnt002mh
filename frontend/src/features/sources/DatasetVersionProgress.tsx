import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { JobOut, JobPage, SourceOut } from "../../api/contracts";
import { projectJobEventsUrl } from "../../api/client";
import { queryKeys } from "../../api/queryKeys";
import { syncProjectJobList, syncTerminalJob } from "../../api/querySync";
import { DisclosureDialog } from "../../components/DisclosureDialog";
import { getJobPresentation } from "./jobPresentation";

type JobPhase = NonNullable<JobOut["phase"]>;
type JobState = JobOut["state"];
type EventSourceState = "connecting" | "connected" | "reconnecting" | "unavailable";
type StageState = "completed" | "current" | "pending" | "failed" | "interrupted" | "skipped" | "unavailable";

interface PhaseEvent {
  eventId: number;
  phase: JobPhase | null;
}

interface StageDefinition {
  phase: JobPhase;
  title: string;
  description: string;
}

interface DatasetVersionProgressProps {
  pid: string;
  sourceFormat: SourceOut["detected_format"];
  job: JobOut;
}

const STAGE_DETAILS: Record<JobPhase, Omit<StageDefinition, "phase">> = {
  source_loading: { title: "Load Source", description: "Load the stored Source record for this Project." },
  source_integrity_check: { title: "Verify Source integrity", description: "Check the original Source against its recorded identity." },
  resource_preflight: { title: "Check available resources", description: "Confirm the conversion has an available temporary-storage budget." },
  csv_sniffing: { title: "Detect delimited-text format", description: "Inspect CSV or TSV structure and record its parsing settings." },
  raw_text_writing: { title: "Stage raw text", description: "Write parsed source fields to the intermediate Raw Text Parquet artifact." },
  raw_identity_verification: { title: "Verify staged identity", description: "Check that staged text preserves the parsed source records." },
  ndjson_text_staging: { title: "Stage NDJSON records", description: "Read newline-delimited JSON records into bounded text staging." },
  schema_census: { title: "Infer schema", description: "Scan the full staged dataset to propose column types." },
  typed_parquet_writing: { title: "Write canonical Parquet", description: "Convert staged text using strict casts and the inferred schema." },
  profiling: { title: "Compute profile", description: "Compute the local profile used by the current publication flow." },
  parquet_validation: { title: "Validate Parquet", description: "Decode and verify the Parquet output." },
  raw_parquet_validation: { title: "Validate Raw Text Parquet", description: "Decode the full raw artifact and verify its schema and row count." },
  typed_parquet_validation: { title: "Validate canonical Parquet", description: "Decode the full typed artifact and verify its schema and row count." },
  source_revalidation: { title: "Recheck original Source", description: "Confirm the original file remained unchanged during conversion." },
  artifact_hashing: { title: "Hash output artifacts", description: "Calculate identities for the validated output artifacts." },
  publication: { title: "Publish Dataset Version", description: "Atomically publish the immutable Dataset Version and its artifacts." },
  existing_parquet_validation: { title: "Validate existing Parquet", description: "Validate the stored Parquet Source and compute its profile in this combined phase." },
};

const CSV_PHASES: JobPhase[] = [
  "source_loading",
  "source_integrity_check",
  "resource_preflight",
  "csv_sniffing",
  "raw_text_writing",
  "raw_identity_verification",
  "schema_census",
  "typed_parquet_writing",
  "profiling",
  "raw_parquet_validation",
  "typed_parquet_validation",
  "source_revalidation",
  "artifact_hashing",
  "publication",
];

const NDJSON_PHASES: JobPhase[] = [
  "source_loading",
  "source_integrity_check",
  "resource_preflight",
  "ndjson_text_staging",
  "raw_text_writing",
  "raw_identity_verification",
  "schema_census",
  "typed_parquet_writing",
  "profiling",
  "raw_parquet_validation",
  "typed_parquet_validation",
  "source_revalidation",
  "artifact_hashing",
  "publication",
];

const PARQUET_PHASES: JobPhase[] = [
  "source_loading",
  "source_integrity_check",
  "existing_parquet_validation",
];

const VALID_PHASES = new Set<JobPhase>(Object.keys(STAGE_DETAILS) as JobPhase[]);
const TERMINAL_EVENT_STATES: Record<string, JobState | undefined> = {
  "job.succeeded": "succeeded",
  "job.failed": "failed",
  "job.cancelled": "cancelled",
};

function phasePlan(format: SourceOut["detected_format"]): StageDefinition[] | null {
  const phases = format === "csv" || format === "tsv"
    ? CSV_PHASES
    : format === "ndjson"
      ? NDJSON_PHASES
      : format === "parquet"
        ? PARQUET_PHASES
        : null;
  return phases?.map((phase) => ({ phase, ...STAGE_DETAILS[phase] })) ?? null;
}

function eventPayload(value: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(value);
    return typeof parsed === "object" && parsed !== null
      ? parsed as Record<string, unknown>
      : null;
  } catch {
    return null;
  }
}

function isJobState(value: unknown): value is JobState {
  return value === "queued" || value === "running" || value === "cancel_requested" ||
    value === "succeeded" || value === "failed" || value === "cancelled";
}

function latestPhaseEvent(events: PhaseEvent[]): PhaseEvent | null {
  return events.reduce<PhaseEvent | null>(
    (latest, event) => latest === null || event.eventId > latest.eventId ? event : latest,
    null,
  );
}

function updateCachedJob(
  queryClient: ReturnType<typeof useQueryClient>,
  pid: string,
  jobId: string,
  eventId: number,
  update: (job: JobOut) => Partial<JobOut>,
): void {
  queryClient.setQueryData<JobPage>(queryKeys.projectJobs(pid), (page) => {
    if (!page) return page;
    let changed = false;
    const items = page.items.map((item) => {
      if (item.id !== jobId || eventId <= item.last_event_id) return item;
      changed = true;
      return { ...item, ...update(item), last_event_id: eventId };
    });
    return changed ? { ...page, items } : page;
  });
}

function elapsedLabel(job: JobOut, now: number): string | null {
  if (!job.started_at) return null;
  const start = Date.parse(job.started_at);
  const end = job.finished_at ? Date.parse(job.finished_at) : now;
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return null;
  const totalSeconds = Math.floor((end - start) / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  const formatted = hours > 0
    ? `${hours}:${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`
    : `${minutes}:${String(seconds).padStart(2, "0")}`;
  return `Elapsed ${formatted}`;
}

function statusForStage(
  index: number,
  plan: StageDefinition[],
  state: JobState,
  currentPhase: JobPhase | null,
  failureStage: JobPhase | null,
  interruptedPhase: JobPhase | null,
  historyAvailable: boolean,
): StageState {
  const currentIndex = plan.findIndex((item) => item.phase === currentPhase);
  const failedIndex = plan.findIndex((item) => item.phase === failureStage);
  const interruptedIndex = plan.findIndex((item) => item.phase === interruptedPhase);

  if (state === "succeeded") return "completed";
  if (state === "failed") {
    if (index === failedIndex && failedIndex >= 0) return "failed";
    if (failedIndex >= 0 && index > failedIndex) return "skipped";
    if (failedIndex >= 0 && index < failedIndex) return historyAvailable ? "completed" : "unavailable";
    return "unavailable";
  }
  if (state === "cancelled") {
    if (interruptedIndex < 0) return "skipped";
    if (index === interruptedIndex) return "interrupted";
    if (index > interruptedIndex) return "skipped";
    return historyAvailable ? "completed" : "unavailable";
  }
  if (currentIndex < 0) return historyAvailable ? "pending" : "unavailable";
  if (index === currentIndex) return "current";
  if (index < currentIndex) return historyAvailable ? "completed" : "unavailable";
  return "pending";
}

function statusText(status: StageState): string {
  switch (status) {
    case "completed": return "Completed";
    case "current": return "In progress";
    case "pending": return "Not started";
    case "failed": return "Failed";
    case "interrupted": return "Stopped";
    case "skipped": return "Skipped";
    case "unavailable": return "Not recorded";
  }
}

export function DatasetVersionProgress({ pid, sourceFormat, job }: DatasetVersionProgressProps) {
  const queryClient = useQueryClient();
  const plan = useMemo(() => phasePlan(sourceFormat), [sourceFormat]);
  const [phaseEvents, setPhaseEvents] = useState<PhaseEvent[]>([]);
  const [historyAvailable, setHistoryAvailable] = useState(true);
  const [recovered, setRecovered] = useState(false);
  const [streamState, setStreamState] = useState<EventSourceState>(() =>
    typeof EventSource === "undefined" ? "unavailable" : "connecting",
  );
  const [streamStateEvidence, setStreamStateEvidence] = useState<{ eventId: number; state: JobState } | null>(null);
  const [streamFailureStage, setStreamFailureStage] = useState<JobPhase | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const lastEventId = useRef(-1);
  const synchronizedTerminal = useRef<string | null>(null);
  const jobRef = useRef(job);
  const jobId = job.id;
  const jobState = job.state;
  const state = streamStateEvidence && streamStateEvidence.eventId > job.last_event_id
    ? streamStateEvidence.state
    : job.state;
  const latestPhase = latestPhaseEvent(phaseEvents);
  const hasNewPhaseEvidence = latestPhase !== null && latestPhase.eventId > job.last_event_id;
  const currentPhaseEvidence = hasNewPhaseEvidence ? latestPhase.phase : job.phase ?? null;
  const presentation = getJobPresentation({ ...job, state, phase: currentPhaseEvidence, recovered });
  const interruptedPhase = state === "cancelled"
    ? hasNewPhaseEvidence ? latestPhase.phase : job.phase ?? null
    : null;

  useEffect(() => {
    jobRef.current = job;
  }, [job]);

  useEffect(() => {
    const active = ["queued", "running", "cancel_requested"].includes(state);
    if (!active) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [state, job.started_at]);

  useEffect(() => {
    const active = ["queued", "running", "cancel_requested"].includes(jobState);
    if (!active || typeof EventSource === "undefined") return;

    const source = new EventSource(projectJobEventsUrl(pid, jobId));
    source.onopen = () => setStreamState("connected");
    source.onerror = () => setStreamState("reconnecting");

    function syncTerminal(state: JobState, eventId: number, failureStage?: JobPhase | null) {
      if (eventId > jobRef.current.last_event_id) setStreamStateEvidence({ eventId, state });
      updateCachedJob(queryClient, pid, jobId, eventId, () => ({
        state,
        ...(failureStage === undefined ? {} : { failure_stage: failureStage }),
      }));
      const currentJob = jobRef.current;
      if (synchronizedTerminal.current !== jobId && currentJob.id === jobId) {
        synchronizedTerminal.current = jobId;
        void syncTerminalJob(queryClient, pid, { ...currentJob, state });
      }
    }

    function acceptEvent(event: MessageEvent<string>, eventName: string) {
      const body = eventPayload(event.data);
      if (!body) return;
      const eventId = Number(event.lastEventId || body.event_id || body.last_event_id);
      if (!Number.isSafeInteger(eventId) || eventId < 0 || eventId <= lastEventId.current) return;
      if (eventName === "snapshot" && eventId < jobRef.current.last_event_id) return;
      lastEventId.current = eventId;

      if (eventName === "snapshot") {
        const snapshotState = body.state;
        if (!isJobState(snapshotState)) return;
        setHistoryAvailable(false);
        const phase = typeof body.phase === "string" && VALID_PHASES.has(body.phase as JobPhase)
          ? body.phase as JobPhase
          : null;
        setPhaseEvents([{ eventId, phase: snapshotState === "running" ? phase : null }]);
        const failure = typeof body.failure_stage === "string" && VALID_PHASES.has(body.failure_stage as JobPhase)
          ? body.failure_stage as JobPhase
          : null;
        setStreamFailureStage(failure);
        if (eventId > jobRef.current.last_event_id) {
          setStreamStateEvidence({ eventId, state: snapshotState });
        }
        updateCachedJob(queryClient, pid, jobId, eventId, () => ({
          state: snapshotState,
          phase,
          failure_stage: failure,
        }));
        if (["succeeded", "failed", "cancelled"].includes(snapshotState)) {
          syncTerminal(snapshotState, eventId, failure);
          source.close();
        }
        return;
      }

      if (eventName === "job.started") {
        setPhaseEvents([{ eventId, phase: null }]);
        setRecovered(false);
        if (eventId > jobRef.current.last_event_id) setStreamStateEvidence({ eventId, state: "running" });
        updateCachedJob(queryClient, pid, jobId, eventId, () => ({ state: "running", phase: null }));
      }

      if (eventName === "job.recovered") {
        setPhaseEvents([{ eventId, phase: null }]);
        setHistoryAvailable(false);
        setRecovered(true);
        if (eventId > jobRef.current.last_event_id) setStreamStateEvidence({ eventId, state: "running" });
        updateCachedJob(queryClient, pid, jobId, eventId, () => ({ state: "running", phase: null }));
        void syncProjectJobList(queryClient, pid);
      }

      if (eventName === "job.progress") {
        const payload = typeof body.payload === "object" && body.payload !== null
          ? body.payload as Record<string, unknown>
          : {};
        const eventState = isJobState(payload.state) ? payload.state : null;
        const phase = typeof payload.phase === "string" && VALID_PHASES.has(payload.phase as JobPhase)
          ? payload.phase as JobPhase
          : null;
        if (phase && eventState === "running") {
          setPhaseEvents((previous) => latestPhaseEvent(previous)?.phase === phase
            ? previous
            : [...previous, { eventId, phase }]);
        }
        if (eventState) {
          if (eventState === "running") setRecovered(false);
          if (eventId > jobRef.current.last_event_id) setStreamStateEvidence({ eventId, state: eventState });
          updateCachedJob(queryClient, pid, jobId, eventId, (current) => ({
            state: eventState,
            ...(phase === null ? {} : { phase }),
            progress: {
              ...current.progress,
              ...(payload.stage === "queued" || payload.stage === "validating" || payload.stage === "converting" ||
                payload.stage === "verifying" || payload.stage === "publishing" || payload.stage === "profiling"
                ? { stage: payload.stage }
                : {}),
              ...(typeof payload.completed === "number" && Number.isSafeInteger(payload.completed) && payload.completed >= 0
                ? { completed: payload.completed }
                : {}),
              ...(typeof payload.total === "number" && Number.isSafeInteger(payload.total) && payload.total >= 0
                ? { total: payload.total }
                : {}),
              ...(payload.unit === "items" || payload.unit === "bytes" || payload.unit === "rows"
                ? { unit: payload.unit }
                : {}),
            },
          }));
        }
      }

      const terminal = TERMINAL_EVENT_STATES[eventName];
      if (terminal) {
        let failureStage: JobPhase | null = null;
        if (terminal === "failed") {
          const payload = typeof body.payload === "object" && body.payload !== null
            ? body.payload as Record<string, unknown>
            : {};
          const failure = typeof payload === "object" && payload !== null
            ? payload.failure_stage
            : undefined;
          failureStage = typeof failure === "string" && VALID_PHASES.has(failure as JobPhase)
            ? failure as JobPhase
            : null;
          setStreamFailureStage(failureStage);
        }
        syncTerminal(terminal, eventId, failureStage);
        source.close();
      }
    }

    const eventNames = [
      "snapshot",
      "job.started",
      "job.progress",
      "job.recovered",
      "job.succeeded",
      "job.failed",
      "job.cancelled",
    ];
    for (const eventName of eventNames) {
      source.addEventListener(eventName, (event) => acceptEvent(event as MessageEvent<string>, eventName));
    }
    return () => source.close();
  }, [pid, queryClient, jobId, jobState]);

  useEffect(() => {
    if (!["succeeded", "failed", "cancelled"].includes(job.state)) return;
    if (synchronizedTerminal.current === job.id) return;
    synchronizedTerminal.current = job.id;
    void syncTerminalJob(queryClient, pid, job);
  }, [job, pid, queryClient]);

  if (!plan) {
    return <p className="dataset-version-progress__notice">Stage history is unavailable for this Source format.</p>;
  }

  const failureStage = streamFailureStage ?? job.failure_stage ?? null;
  const stageStates = plan.map((stage, index) => ({
    stage,
    state: statusForStage(index, plan, state, presentation.activePhase, failureStage, interruptedPhase, historyAvailable),
  }));
  const currentStage = stageStates.find((item) => item.state === "current")?.stage;
  const completedCount = stageStates.filter((item) => item.state === "completed").length;
  const pendingCount = stageStates.filter((item) => item.state === "pending" || item.state === "current").length;
  const elapsed = elapsedLabel(job, now);
  const title = state === "succeeded" ? "Dataset Version created" : state === "failed" ? "Dataset Version creation failed" : "Creating Dataset Version";
  const liveUpdateText = streamState === "connected"
    ? "Live updates connected."
    : streamState === "reconnecting"
      ? "Live updates reconnecting; status also refreshes periodically."
      : streamState === "unavailable"
        ? "Live updates are unavailable; status refreshes periodically."
        : "Connecting to live updates…";

  return (
    <div className="dataset-version-progress" aria-label="Dataset Version creation progress">
      <div className="dataset-version-progress__header">
        <h3>{title}</h3>
        <span
          aria-label={`Job status: ${presentation.stateLabel}`}
          className={`dataset-version-progress__badge dataset-version-progress__badge--${state}`}
          role="status"
        >
          {presentation.stateLabel}
        </span>
      </div>
      <div className="dataset-version-progress__summary">
        <p aria-live="polite" className="dataset-version-progress__count">
          {state === "succeeded" || historyAvailable
            ? `${completedCount} of ${plan.length} stages completed${state === "queued" || state === "running" || state === "cancel_requested" ? ` · ${pendingCount} remaining` : ""}`
            : recovered
            ? "Stage progress is unavailable after worker recovery."
            : "Stage history is incomplete."}
        </p>
        {elapsed ? <p className="dataset-version-progress__elapsed">{elapsed}</p> : null}
      </div>
      {currentStage ? (
        <p className="dataset-version-progress__current" aria-live="polite">
          Current: <strong>{presentation.phaseLabel}</strong>
        </p>
      ) : null}
      {["queued", "running", "cancel_requested"].includes(state) ? (
        <p className="dataset-version-progress__connection" aria-live="polite">{liveUpdateText}</p>
      ) : null}
      <DisclosureDialog
        title="Dataset Version stages"
        triggerClassName="dataset-version-progress__details-trigger"
        triggerLabel={`View stage details (${plan.length})`}
      >
        <ol className="dataset-version-progress__segments" aria-hidden="true">
          {stageStates.map(({ stage, state: stageState }) => (
            <li className={`dataset-version-progress__segment dataset-version-progress__segment--${stageState}`} key={stage.phase} />
          ))}
        </ol>
        <ol className="dataset-version-progress__timeline" aria-label="Dataset Version creation stages">
          {stageStates.map(({ stage, state: stageState }) => (
            <li className={`dataset-version-progress__step dataset-version-progress__step--${stageState}`} key={stage.phase}>
              <span className="dataset-version-progress__marker" aria-hidden="true">
                {stageState === "completed" ? "✓" : stageState === "failed" ? "!" : stageState === "interrupted" ? "Ⅱ" : stageState === "current" ? <span className="dataset-version-progress__spinner" /> : null}
              </span>
              <div className="dataset-version-progress__step-content">
                <div className="dataset-version-progress__step-heading">
                  <strong>{stage.title}</strong>
                  <span>{statusText(stageState)}</span>
                </div>
                <p>{stage.description}</p>
              </div>
            </li>
          ))}
        </ol>
      </DisclosureDialog>
      {state === "failed" && !failureStage ? (
        <p className="dataset-version-progress__notice">The backend did not record which stage failed.</p>
      ) : null}
      {!historyAvailable && !recovered && state !== "succeeded" ? (
        <p className="dataset-version-progress__notice">Some earlier stage events are unavailable; they are not marked complete.</p>
      ) : null}
    </div>
  );
}
