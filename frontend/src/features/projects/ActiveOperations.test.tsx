import type { UseQueryResult } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { JobOut, JobPage, WorkflowOut } from "../../api/contracts";
import { makeWorkflowResponse, PROJECT_ALPHA_ID } from "../../test/factories";
import { ActiveOperations } from "./ActiveOperations";

const DATASET_A = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
const SOURCE_A = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
const JOB_A = "01ARZ3NDEKTSV4RRFFQ69G5FAW";

function job(overrides: Partial<JobOut> = {}): JobOut {
  return {
    id: JOB_A,
    project_id: PROJECT_ALPHA_ID,
    source_id: SOURCE_A,
    dataset_id: DATASET_A,
    kind: "source_conversion",
    state: "queued",
    progress: { stage: "converting", completed: 8, total: 14, unit: "rows" },
    phase: "schema_census",
    result: null,
    error_code: null,
    error_category: null,
    failure_stage: null,
    attempt: 1,
    created_at: "2026-12-03T00:00:00Z",
    updated_at: "2026-12-03T00:00:00Z",
    started_at: null,
    finished_at: null,
    last_event_id: 4,
    ...overrides,
  };
}

function workflow(recovered?: boolean): WorkflowOut {
  const base = makeWorkflowResponse();
  return {
    ...base,
    datasets: [{
      dataset_id: DATASET_A,
      name: "Synthetic Dataset",
      version_count: 0,
      latest_valid_version: null,
      latest_valid_nodes: [],
      last_activity: "2026-12-03T00:00:00Z",
      attention_state: "none",
      attention_version_id: null,
      attention_stage: null,
      attention_reason_code: null,
      latest_operation: recovered === undefined ? null : {
        job_id: JOB_A,
        source_id: SOURCE_A,
        state: "running",
        stage: "converting",
        phase: "raw_text_writing",
        recovered,
      },
    }],
  };
}

function query(
  items: JobOut[] | undefined,
  options: { pending?: boolean; error?: boolean; refetchError?: boolean; fetching?: boolean; limit?: number } = {},
): UseQueryResult<JobPage, Error> {
  return {
    data: items ? { items, limit: options.limit ?? 50 } : undefined,
    isPending: options.pending ?? false,
    isError: options.error ?? false,
    isRefetchError: options.refetchError ?? false,
    isFetching: options.fetching ?? false,
    refetch: vi.fn(() => Promise.resolve({} as never)),
  } as unknown as UseQueryResult<JobPage, Error>;
}

function renderOperations(jobs: JobOut[], stateWorkflow = workflow(false)) {
  return render(
    <MemoryRouter>
      <ActiveOperations projectId={PROJECT_ALPHA_ID} workflow={stateWorkflow} query={query(jobs)} />
    </MemoryRouter>,
  );
}

describe("ActiveOperations", () => {
  it("presents queued Jobs as waiting without their remembered phase or counters", () => {
    renderOperations([job({ state: "queued", phase: "schema_census" })]);
    const section = screen.getByRole("region", { name: "Active Operations" });
    expect(within(section).getByRole("status")).toHaveTextContent("Waiting for a worker");
    expect(section.textContent).not.toMatch(/schema census|8 of 14/);
  });

  it("shows only current running phase and progress from a non-recovered workflow snapshot", () => {
    renderOperations([job({
      state: "running",
      phase: "raw_text_writing",
      progress: { stage: "converting", completed: 4, total: 9, unit: "rows" },
    })], workflow(false));
    const section = screen.getByRole("region", { name: "Active Operations" });
    expect(within(section).getByRole("status")).toHaveTextContent("Running · Stage raw text · 4 of 9 rows");
  });

  it("marks a recovered Job and hides stale phase and progress", () => {
    renderOperations([job({ state: "running", phase: "raw_text_writing" })], workflow(true));
    const section = screen.getByRole("region", { name: "Active Operations" });
    expect(within(section).getByRole("status")).toHaveTextContent("Running — recovered");
    expect(section.textContent).not.toMatch(/Stage raw text|8 of 14/);
  });

  it("hides phase and progress when recovery evidence is unavailable", () => {
    renderOperations([job({ state: "running" })], workflow());
    const section = screen.getByRole("region", { name: "Active Operations" });
    expect(within(section).getByRole("status")).toHaveTextContent("Running");
    expect(section.textContent).not.toMatch(/schema census|8 of 14/);
  });

  it("shows cancellation pending without treating the prior phase as active", () => {
    renderOperations([job({ state: "cancel_requested" })]);
    const section = screen.getByRole("region", { name: "Active Operations" });
    expect(within(section).getByRole("status")).toHaveTextContent("Cancellation pending");
    expect(section.textContent).not.toMatch(/schema census|8 of 14/);
  });

  it("excludes terminal Jobs and reports a truthful empty state", () => {
    renderOperations([job({ state: "succeeded" }), job({ id: "failed", state: "failed" }), job({ id: "cancelled", state: "cancelled" })]);
    expect(screen.getByText("No active operations.")).toBeInTheDocument();
    expect(screen.queryByText("Job failed")).not.toBeInTheDocument();
  });

  it("links the operation to the correct Dataset and Source context", () => {
    renderOperations([job({ state: "running" })]);
    const section = screen.getByRole("region", { name: "Active Operations" });
    expect(within(section).getByRole("link", { name: "Open Dataset" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_A}`,
    );
    expect(within(section).getByRole("link", { name: "View conversion progress" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/sources#source-${SOURCE_A}`,
    );
    expect(within(section).getByText(`Job ${JOB_A}`)).toBeInTheDocument();
  });

  it("shows loading, error and retry states without leaking server error text", async () => {
    const retry = vi.fn(() => Promise.resolve({} as never));
    const pendingQuery = query(undefined, { pending: true });
    const { rerender } = render(
      <MemoryRouter><ActiveOperations projectId={PROJECT_ALPHA_ID} workflow={workflow()} query={pendingQuery} /></MemoryRouter>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Loading active operations");

    const errorQuery = { ...query(undefined, { error: true }), refetch: retry } as UseQueryResult<JobPage, Error>;
    rerender(<MemoryRouter><ActiveOperations projectId={PROJECT_ALPHA_ID} workflow={workflow()} query={errorQuery} /></MemoryRouter>);
    expect(screen.getByRole("alert")).toHaveTextContent("Active operations are unavailable right now.");
    expect(screen.queryByText(/internal sentinel/i)).not.toBeInTheDocument();
    screen.getByRole("button", { name: "Retry" }).click();
    expect(retry).toHaveBeenCalledOnce();
  });

  it("explains when the Project Jobs response reached its item limit", () => {
    const items = Array.from({ length: 2 }, (_, index) => job({ id: `job-${index}`, state: "queued" }));
    render(
      <MemoryRouter><ActiveOperations projectId={PROJECT_ALPHA_ID} workflow={workflow()} query={query(items, { limit: 2 })} /></MemoryRouter>,
    );
    expect(screen.getByText("This list reflects the latest 2 Project Jobs returned by the API.")).toBeInTheDocument();
  });
});
