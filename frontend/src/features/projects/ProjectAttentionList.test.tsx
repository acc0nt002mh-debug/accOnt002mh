import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import type { JobOut, WorkflowOut } from "../../api/contracts";
import { makeWorkflowResponse, PROJECT_ALPHA_ID } from "../../test/factories";
import { ProjectAttentionList } from "./ProjectAttentionList";

const DATASET_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
const VERSION_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAX";

function attentionWorkflow(attention: "none" | "needs_attention" = "needs_attention"): WorkflowOut {
  return makeWorkflowResponse({
    datasets: [{
      dataset_id: DATASET_ID,
      name: "Synthetic dataset",
      version_count: 2,
      latest_valid_version: { version_id: VERSION_ID, version_number: 2, row_count: 10, created_at: "2026-12-02T00:00:00Z" },
      latest_valid_nodes: [],
      last_activity: "2026-12-03T00:00:00Z",
      attention_state: attention,
      attention_version_id: attention === "needs_attention" ? VERSION_ID : null,
      attention_stage: attention === "needs_attention" ? "canonical" : null,
      attention_reason_code: attention === "needs_attention" ? "publication_metadata_invalid" : null,
      latest_operation: null,
    }],
  });
}

function jobWithUnsafeMessage(): JobOut {
  return {
    id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
    project_id: PROJECT_ALPHA_ID,
    source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
    dataset_id: DATASET_ID,
    kind: "source_conversion",
    state: "failed",
    progress: { stage: "converting", completed: 0, total: 1, unit: "items" },
    phase: null,
    failure_stage: "schema_census",
    error_category: "conversion",
    error_code: "CONVERSION_FAILED",
    result: null,
    attempt: 1,
    created_at: "2026-12-03T00:00:00Z",
    updated_at: "2026-12-03T00:00:01Z",
    started_at: "2026-12-03T00:00:00Z",
    finished_at: "2026-12-03T00:00:01Z",
    last_event_id: 3,
    server_message: "XADB_EXCEPTION_ARG_SENTINEL_C:\\Users\\synthetic\\private.csv",
  } as JobOut;
}

describe("ProjectAttentionList", () => {
  it("renders an unresolved Version issue with the exact Version link and safe failure copy", () => {
    render(
      <MemoryRouter>
        <ProjectAttentionList projectId={PROJECT_ALPHA_ID} workflow={attentionWorkflow()} jobs={[jobWithUnsafeMessage()]} />
      </MemoryRouter>,
    );

    const region = screen.getByRole("region", { name: "Attention" });
    expect(within(region).getByRole("heading", { name: "Synthetic dataset" })).toBeInTheDocument();
    expect(within(region).getByText("Version 2 · Canonical data")).toBeInTheDocument();
    expect(within(region).getByRole("link", { name: "Open affected Version" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_ID}/versions/${VERSION_ID}`,
    );
    expect(region.textContent).not.toContain("XADB_EXCEPTION_ARG_SENTINEL");
    expect(region.textContent).not.toContain("schema_census");
    expect(region.textContent).not.toContain("CONVERSION_FAILED");
  });

  it("omits the Attention section when there are no unresolved issues", () => {
    render(
      <MemoryRouter>
        <ProjectAttentionList projectId={PROJECT_ALPHA_ID} workflow={attentionWorkflow("none")} jobs={[jobWithUnsafeMessage()]} />
      </MemoryRouter>,
    );
    expect(screen.queryByRole("region", { name: "Attention" })).not.toBeInTheDocument();
  });
});
