import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { queryKeys } from "../../api/queryKeys";
import type { JobOut, SourceOut } from "../../api/contracts";
import { DatasetVersionProgress } from "./DatasetVersionProgress";

const PROJECT_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAW";
const JOB_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAZ";

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  readonly url: string;
  closed = false;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  private listeners = new Map<string, Array<(event: MessageEvent<string>) => void>>();

  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: EventListenerOrEventListenerObject) {
    const callbacks = this.listeners.get(type) ?? [];
    callbacks.push((event) => {
      if (typeof listener === "function") listener(event);
      else listener.handleEvent(event);
    });
    this.listeners.set(type, callbacks);
  }

  close() {
    this.closed = true;
  }

  emit(type: string, id: number, data: unknown) {
    const event = new MessageEvent<string>(type, {
      data: JSON.stringify(data),
      lastEventId: String(id),
    });
    for (const listener of this.listeners.get(type) ?? []) listener(event);
  }
}

function makeJob(overrides: Partial<JobOut> = {}): JobOut {
  return {
    id: JOB_ID,
    project_id: PROJECT_ID,
    source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
    kind: "source_conversion",
    state: "running",
    progress: { stage: "converting", completed: 0, total: 0, unit: "items" },
    phase: null,
    failure_stage: null,
    error_category: null,
    result: null,
    error_code: null,
    attempt: 1,
    created_at: "2026-12-11T10:00:00Z",
    updated_at: "2026-12-11T10:00:01Z",
    started_at: "2026-12-11T10:00:00Z",
    finished_at: null,
    last_event_id: 0,
    ...overrides,
  };
}

function progressEvent(phase: string) {
  return { event_type: "job.progress", payload: { state: "running", phase } };
}

function getStep(title: string): HTMLElement {
  openStageDetails();
  const timeline = within(screen.getByRole("list", { name: "Dataset Version creation stages" }));
  const step = timeline.getByText(title).closest("li");
  if (!step) throw new Error(`Missing timeline step: ${title}`);
  return step;
}

function openStageDetails() {
  const trigger = screen.getByRole("button", { name: /View stage details/ });
  if (!screen.queryByRole("dialog", { name: "Dataset Version stages" })) fireEvent.click(trigger);
}

function renderProgress(job: JobOut, sourceFormat: SourceOut["detected_format"] = "csv") {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const result = render(
    <QueryClientProvider client={queryClient}>
      <DatasetVersionProgress pid={PROJECT_ID} sourceFormat={sourceFormat} job={job} />
    </QueryClientProvider>,
  );
  return { ...result, queryClient };
}

afterEach(() => {
  vi.unstubAllGlobals();
  FakeEventSource.instances = [];
});

describe("DatasetVersionProgress", () => {
  it("does not present a queued Job's persisted phase as current work", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    renderProgress(makeJob({
      state: "queued",
      phase: "schema_census",
      progress: { stage: "converting", completed: 8, total: 14, unit: "items" },
    }));

    expect(screen.getByRole("status", { name: "Job status: Waiting for a worker" })).toHaveTextContent("Waiting for a worker");
    expect(screen.getByText("Waiting for a worker")).toBeInTheDocument();
    expect(screen.queryByText(/Current:/)).not.toBeInTheDocument();
    openStageDetails();
    expect(getStep("Infer schema")).toHaveClass("dataset-version-progress__step--pending");
  });

  it("shows a running Job without an authoritative phase without inventing the next stage", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    renderProgress(makeJob({ state: "running", phase: null }));
    expect(screen.getByRole("status", { name: "Job status: Running" })).toBeInTheDocument();
    expect(screen.queryByText(/Current:/)).not.toBeInTheDocument();
    expect(screen.queryByText(/%|\bETA\b|\bNext:/i)).not.toBeInTheDocument();
  });

  it("uses actual source-format phase plans for delimited text, NDJSON, and Parquet", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const { unmount } = renderProgress(makeJob({ state: "queued" }), "csv");
    openStageDetails();
    expect(screen.getByText("Detect delimited-text format")).toBeInTheDocument();
    expect(screen.queryByText("Validate existing Parquet")).not.toBeInTheDocument();
    unmount();

    const ndjson = renderProgress(makeJob({ state: "queued" }), "ndjson");
    openStageDetails();
    expect(screen.getByText("Stage NDJSON records")).toBeInTheDocument();
    expect(screen.queryByText("Detect delimited-text format")).not.toBeInTheDocument();
    ndjson.unmount();

    renderProgress(makeJob({ state: "queued" }), "parquet");
    openStageDetails();
    expect(screen.getByText("Validate existing Parquet")).toBeInTheDocument();
    expect(screen.queryByText("Compute profile")).not.toBeInTheDocument();
    expect(screen.queryByText("Write canonical Parquet")).not.toBeInTheDocument();
  });

  it("reconstructs completed, current, and pending stages from persisted phase events", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const job = makeJob({ phase: "schema_census", last_event_id: 6 });
    renderProgress(job);
    const stream = FakeEventSource.instances[0];
    act(() => stream.onopen?.());
    expect(stream.url).toBe(`/api/v1/projects/${PROJECT_ID}/jobs/${JOB_ID}/events`);
    act(() => {
      ["source_loading", "source_integrity_check", "resource_preflight", "csv_sniffing", "raw_text_writing", "raw_identity_verification", "schema_census"].forEach((phase, index) => {
        stream.emit("job.progress", index + 1, {
          event_id: index + 1,
          event_type: "job.progress",
          payload: { phase, private_value: "raw-cell-must-not-render" },
        });
      });
    });

    expect(screen.getByText(/Current:/)).toHaveTextContent("Infer schema");
    expect(getStep("Verify Source integrity")).toHaveClass("dataset-version-progress__step--completed");
    expect(getStep("Infer schema")).toHaveClass("dataset-version-progress__step--current");
    expect(getStep("Write canonical Parquet")).toHaveClass("dataset-version-progress__step--pending");
    expect(screen.getByText("6 of 14 stages completed · 8 remaining")).toBeInTheDocument();
    expect(screen.queryByText(/\d+%/)).not.toBeInTheDocument();
    expect(screen.queryByText("raw-cell-must-not-render")).not.toBeInTheDocument();
    expect(screen.getByText("Live updates connected.")).toBeInTheDocument();
  });

  it("clears the old phase on recovery and accepts only later monotonic event evidence", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    renderProgress(makeJob({
      phase: "raw_text_writing",
      progress: { stage: "converting", completed: 8, total: 14, unit: "items" },
    }));
    const stream = FakeEventSource.instances[0];

    act(() => stream.emit("job.progress", 1, progressEvent("schema_census")));
    expect(screen.getByText(/Current:/)).toHaveTextContent("Infer schema");

    act(() => {
      stream.emit("job.recovered", 2, { event_type: "job.recovered", payload: { state: "running" } });
    });
    expect(screen.getByText("Running — recovered")).toBeInTheDocument();
    expect(screen.getByText("Stage progress is unavailable after worker recovery.")).toBeInTheDocument();
    expect(screen.queryByText(/8 of 14/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Current:/)).not.toBeInTheDocument();
    expect(getStep("Infer schema")).toHaveClass("dataset-version-progress__step--unavailable");

    act(() => {
      stream.emit("job.progress", 4, progressEvent("csv_sniffing"));
      stream.emit("job.progress", 3, progressEvent("typed_parquet_writing"));
    });
    expect(screen.queryByText("Running — recovered")).not.toBeInTheDocument();
    expect(screen.getByText(/Current:/)).toHaveTextContent("Detect delimited-text format");
    expect(getStep("Write canonical Parquet")).toHaveClass("dataset-version-progress__step--pending");
  });

  it("ignores an older reconnect snapshot and applies a newer snapshot in event order", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    renderProgress(makeJob({ phase: null, last_event_id: 0 }));
    const stream = FakeEventSource.instances[0];

    act(() => {
      stream.emit("job.progress", 5, progressEvent("schema_census"));
      stream.emit("snapshot", 4, { state: "running", phase: "raw_text_writing", last_event_id: 4 });
    });
    expect(screen.getByText(/Current:/)).toHaveTextContent("Infer schema");

    act(() => {
      stream.emit("snapshot", 6, { state: "running", phase: "typed_parquet_writing", last_event_id: 6 });
    });
    expect(screen.getByText(/Current:/)).toHaveTextContent("Write canonical Parquet");
  });

  it("ignores duplicate SSE event IDs and resumes through a fresh stream after page refresh", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const first = renderProgress(makeJob({ phase: "source_integrity_check" }));
    const originalStream = FakeEventSource.instances[0];
    act(() => {
      originalStream.emit("job.progress", 1, progressEvent("source_loading"));
      originalStream.emit("job.progress", 2, progressEvent("source_integrity_check"));
      originalStream.emit("job.progress", 2, progressEvent("schema_census"));
    });
    expect(getStep("Verify Source integrity")).toHaveClass("dataset-version-progress__step--current");
    first.unmount();

    renderProgress(makeJob({ phase: "source_integrity_check" }));
    const refreshedStream = FakeEventSource.instances[1];
    act(() => {
      refreshedStream.emit("job.progress", 1, progressEvent("source_loading"));
      refreshedStream.emit("job.progress", 2, progressEvent("source_integrity_check"));
    });
    expect(getStep("Load Source")).toHaveClass("dataset-version-progress__step--completed");
    expect(getStep("Verify Source integrity")).toHaveClass("dataset-version-progress__step--current");
    expect(originalStream.closed).toBe(true);
  });

  it("uses progress events locally and invalidates related queries only at terminal success", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const { queryClient } = renderProgress(makeJob({ phase: "raw_text_writing" }));
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const stream = FakeEventSource.instances[0];

    act(() => stream.emit("job.progress", 1, progressEvent("schema_census")));
    expect(invalidate).not.toHaveBeenCalled();

    act(() => stream.emit("job.succeeded", 2, { event_type: "job.succeeded", payload: { state: "succeeded" } }));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.projectJobs(PROJECT_ID) });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.projectSources(PROJECT_ID) });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.projectWorkflow(PROJECT_ID) });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.projectDatasetData(PROJECT_ID) });
  });

  it("keeps an opened stage disclosure mounted while SSE updates progress", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    renderProgress(makeJob({ phase: "raw_text_writing" }));
    openStageDetails();
    const dialog = screen.getByRole("dialog", { name: "Dataset Version stages" });
    const stream = FakeEventSource.instances[0];

    act(() => stream.emit("job.progress", 1, progressEvent("schema_census")));

    expect(screen.getByRole("dialog", { name: "Dataset Version stages" })).toBe(dialog);
    expect(within(dialog).getByText("Infer schema")).toBeInTheDocument();
  });

  it("marks the reported failure stage and later stages skipped without exposing event details", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    renderProgress(makeJob({ phase: "raw_text_writing" }));
    const stream = FakeEventSource.instances[0];
    act(() => {
      stream.emit("job.progress", 1, progressEvent("source_loading"));
      stream.emit("job.progress", 2, progressEvent("source_integrity_check"));
      stream.emit("job.progress", 3, progressEvent("resource_preflight"));
      stream.emit("job.progress", 4, progressEvent("csv_sniffing"));
      stream.emit("job.progress", 5, progressEvent("raw_text_writing"));
      stream.emit("job.failed", 6, {
        event_type: "job.failed",
        payload: { state: "failed", failure_stage: "raw_text_writing", secret: "private details" },
      });
    });
    expect(screen.getByText("Dataset Version creation failed")).toBeInTheDocument();
    expect(getStep("Detect delimited-text format")).toHaveClass("dataset-version-progress__step--completed");
    expect(getStep("Stage raw text")).toHaveClass("dataset-version-progress__step--failed");
    expect(getStep("Verify staged identity")).toHaveClass("dataset-version-progress__step--skipped");
    expect(screen.queryByText("private details")).not.toBeInTheDocument();
    expect(stream.closed).toBe(true);
  });

  it("distinguishes a cancelled active stage from unstarted stages", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    renderProgress(makeJob());
    const stream = FakeEventSource.instances[0];
    act(() => {
      stream.emit("job.progress", 1, progressEvent("source_loading"));
      stream.emit("job.progress", 2, progressEvent("source_integrity_check"));
      stream.emit("job.cancelled", 3, { event_type: "job.cancelled", payload: { state: "cancelled" } });
    });
    expect(screen.getByText("Cancelled")).toBeInTheDocument();
    expect(getStep("Load Source")).toHaveClass("dataset-version-progress__step--completed");
    expect(getStep("Verify Source integrity")).toHaveClass("dataset-version-progress__step--interrupted");
    expect(getStep("Check available resources")).toHaveClass("dataset-version-progress__step--skipped");
  });

  it("shows all stages complete only after backend success and uses no fabricated percentage", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const job = makeJob({
      state: "succeeded",
      phase: "publication",
      finished_at: "2026-12-11T10:00:10Z",
      result: { dataset_id: "01ARZ3NDEKTSV4RRFFQ69G5FAX", dataset_version_id: "01ARZ3NDEKTSV4RRFFQ69G5FAY" },
    });
    renderProgress(job);
    expect(screen.queryByRole("dialog", { name: "Dataset Version stages" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "View stage details (14)" }));
    const dialog = screen.getByRole("dialog", { name: "Dataset Version stages" });
    expect(screen.getByText("Dataset Version created")).toBeInTheDocument();
    expect(screen.getByText("14 of 14 stages completed")).toBeInTheDocument();
    expect(screen.getByText("Elapsed 0:10")).toBeInTheDocument();
    const timeline = within(dialog).getByRole("list", { name: "Dataset Version creation stages" });
    expect(dialog).toContainElement(timeline);
    expect(within(timeline).getAllByRole("listitem").every((item) => item.classList.contains("dataset-version-progress__step--completed"))).toBe(true);
    expect(screen.queryByText(/\d+%/)).not.toBeInTheDocument();
    fireEvent(dialog, new Event("cancel", { cancelable: true }));
    expect(screen.queryByRole("dialog", { name: "Dataset Version stages" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "View stage details (14)" })).toHaveFocus();
  });

  it("labels history gaps and live-update failure without pretending missing stages completed", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    renderProgress(makeJob({ phase: "schema_census", last_event_id: 20 }));
    const stream = FakeEventSource.instances[0];
    act(() => {
      stream.emit("job.progress", 20, progressEvent("typed_parquet_writing"));
      stream.emit("snapshot", 15, { state: "running", phase: "schema_census", last_event_id: 15 });
      stream.emit("snapshot", 20, { state: "running", phase: "schema_census", last_event_id: 20 });
      stream.emit("snapshot", 21, { state: "running", phase: "schema_census", last_event_id: 21 });
      stream.onerror?.();
    });
    expect(getStep("Load Source")).toHaveClass("dataset-version-progress__step--unavailable");
    expect(getStep("Infer schema")).toHaveClass("dataset-version-progress__step--current");
    expect(screen.getByText("Some earlier stage events are unavailable; they are not marked complete.")).toBeInTheDocument();
    expect(screen.getByText("Live updates reconnecting; status also refreshes periodically.")).toBeInTheDocument();
    expect(stream.closed).toBe(false);
  });

  it("keeps terminal success complete if replay returns a terminal snapshot", () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    renderProgress(makeJob({ phase: "publication" }));
    openStageDetails();
    const stream = FakeEventSource.instances[0];
    act(() => {
      stream.emit("snapshot", 22, { state: "succeeded", phase: "publication", last_event_id: 22 });
    });
    expect(within(screen.getByRole("list", { name: "Dataset Version creation stages" })).getAllByRole("listitem")).toHaveLength(14);
  });
});
