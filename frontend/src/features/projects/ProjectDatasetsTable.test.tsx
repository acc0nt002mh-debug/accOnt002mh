import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import type { WorkflowNode, WorkflowOut } from "../../api/contracts";
import { PROJECT_ALPHA_ID } from "../../test/factories";
import { ProjectDatasetsTable } from "./ProjectDatasetsTable";

const DATASET_A = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
const DATASET_B = "01ARZ3NDEKTSV4RRFFQ69G5FAZ";
const VERSION_A = "01ARZ3NDEKTSV4RRFFQ69G5FAW";
const VERSION_B = "01ARZ3NDEKTSV4RRFFQ69G5FAX";
type WorkflowDatasetSummary = WorkflowOut["datasets"][number];

function node(
  stage: WorkflowNode["stage"],
  state: WorkflowNode["state"] = "unavailable",
  overrides: Partial<WorkflowNode> = {},
): WorkflowNode {
  return {
    stage,
    scope: "version",
    state,
    reason_code: null,
    depends_on: [],
    action: null,
    evidence_refs: [],
    optional: false,
    ...overrides,
  };
}

function dataset(overrides: Partial<WorkflowDatasetSummary> = {}): WorkflowDatasetSummary {
  return {
    dataset_id: DATASET_A,
    name: "Synthetic Dataset A",
    version_count: 1,
    latest_valid_version: {
      version_id: VERSION_A,
      version_number: 4,
      row_count: 123,
      created_at: "2026-12-01T12:00:00Z",
    },
    latest_valid_nodes: [
      node("canonical", "done", { reason_code: "canonical_valid", evidence_refs: ["dataset_version"] }),
      node("baseline_profile", "done", { reason_code: "baseline_profile_valid", evidence_refs: ["baseline_profile"] }),
      node("quality", "unavailable", { reason_code: "quality_unavailable" }),
      node("cleaning_proposal", "unavailable", { reason_code: "cleaning_proposal_unavailable" }),
    ],
    last_activity: "2026-12-03T10:30:00Z",
    attention_state: "none",
    attention_version_id: null,
    attention_stage: null,
    attention_reason_code: null,
    latest_operation: null,
    ...overrides,
  };
}

function renderTable(datasets: WorkflowDatasetSummary[]) {
  return render(
    <MemoryRouter>
      <ProjectDatasetsTable projectId={PROJECT_ALPHA_ID} datasets={datasets} />
    </MemoryRouter>,
  );
}

describe("ProjectDatasetsTable", () => {
  it("renders multiple Datasets as independent rows with Dataset-scoped Version links", () => {
    renderTable([
      dataset(),
      dataset({
        dataset_id: DATASET_B,
        name: "Synthetic Dataset B",
        latest_valid_version: { version_id: VERSION_B, version_number: 2, row_count: 9, created_at: "2026-12-02T00:00:00Z" },
      }),
    ]);

    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(3);
    const rowA = screen.getByRole("row", { name: /Synthetic Dataset A/ });
    const rowB = screen.getByRole("row", { name: /Synthetic Dataset B/ });
    expect(within(rowA).getByRole("link", { name: "Version 4" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_A}/versions/${VERSION_A}`,
    );
    expect(within(rowB).getByRole("link", { name: "Version 2" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_B}/versions/${VERSION_B}`,
    );
    expect(within(rowA).getByText("123 rows")).toBeInTheDocument();
    expect(within(rowB).getByText("9 rows")).toBeInTheDocument();
  });

  it("does not substitute an invalid or missing Version for the latest valid Version", () => {
    renderTable([dataset({ version_count: 3, latest_valid_version: null, latest_valid_nodes: [] })]);
    const row = screen.getByRole("row", { name: /Synthetic Dataset A/ });
    expect(within(row).getByText("No valid Version")).toBeInTheDocument();
    expect(within(row).queryByRole("link", { name: /Version/ })).not.toBeInTheDocument();
    expect(within(row).getAllByText("Status unavailable")).toHaveLength(4);
  });

  it("shows baseline profile completion only when the contract confirms baseline evidence", () => {
    renderTable([dataset()]);
    const row = screen.getByRole("row", { name: /Synthetic Dataset A/ });
    expect(within(row).getByText("Done · baseline")).toBeInTheDocument();
  });

  it("keeps unavailable capabilities distinct from Not started and Ready", () => {
    renderTable([dataset()]);
    const row = screen.getByRole("row", { name: /Synthetic Dataset A/ });
    expect(within(row).getAllByText("Not available yet")).toHaveLength(2);
    expect(within(row).queryByText("Not started")).not.toBeInTheDocument();
    expect(within(row).queryByText("Ready")).not.toBeInTheDocument();
  });

  it("maps unknown workflow states to Status unavailable", () => {
    renderTable([dataset({
      latest_valid_nodes: [node("canonical", "future_state" as WorkflowNode["state"])],
    })]);
    const row = screen.getByRole("row", { name: /Synthetic Dataset A/ });
    expect(within(row).getAllByText("Status unavailable")).toHaveLength(4);
    expect(within(row).queryByText("future_state")).not.toBeInTheDocument();
  });

  it("keeps long names and empty Dataset values usable without fabricating readiness", () => {
    const longName = "Synthetic Dataset ".repeat(10);
    renderTable([dataset({ name: longName, version_count: 0, latest_valid_version: null, latest_valid_nodes: [] })]);
    const row = screen.getByRole("row", { name: new RegExp(longName.trim()) });
    expect(within(row).getByText("No Version yet")).toBeInTheDocument();
    expect(within(row).getAllByText("Status unavailable")).toHaveLength(4);
    expect(within(row).getByText("No active issue recorded")).toBeInTheDocument();
  });

  it("links each Dataset row to its own Dataset detail", () => {
    renderTable([dataset(), dataset({ dataset_id: DATASET_B, name: "B", latest_valid_version: null })]);
    expect(screen.getByRole("link", { name: "Synthetic Dataset A" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_A}`,
    );
    expect(screen.getByRole("link", { name: "B" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_B}`,
    );
  });
});
