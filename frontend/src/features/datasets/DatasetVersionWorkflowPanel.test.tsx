import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { DatasetVersionWorkflow, WorkflowNode } from "../../api/contracts";
import { AppProviders } from "../../app/providers";
import { createAppQueryClient } from "../../app/queryClient";
import { queryKeys } from "../../api/queryKeys";
import { DatasetVersionWorkflowPanel } from "./DatasetVersionWorkflowPanel";

const projectId = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
const datasetId = "01ARZ3NDEKTSV4RRFFQ69G5FAW";
const versionId = "01ARZ3NDEKTSV4RRFFQ69G5FAX";
const sourceId = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
const workflowPath = `/api/v1/projects/${projectId}/datasets/${datasetId}/versions/${versionId}/workflow`;

function node(overrides: Partial<WorkflowNode> = {}): WorkflowNode {
  return {
    stage: "canonical",
    scope: "version",
    state: "done",
    reason_code: "canonical_valid",
    depends_on: [],
    action: null,
    evidence_refs: ["dataset_version", "published_artifact"],
    optional: false,
    ...overrides,
  };
}

function workflow(overrides: Partial<DatasetVersionWorkflow> = {}): DatasetVersionWorkflow {
  return {
    project_id: projectId,
    dataset_id: datasetId,
    version_id: versionId,
    version_number: 1,
    nodes: [
      node(),
      node({
        stage: "baseline_profile",
        state: "done",
        reason_code: "baseline_profile_valid",
        depends_on: ["canonical"],
        evidence_refs: ["baseline_profile"],
      }),
      node({ stage: "extended_profile", state: "unavailable", reason_code: "profile_run_unavailable", evidence_refs: [] }),
      node({ stage: "explore", state: "unavailable", reason_code: "explore_unavailable", evidence_refs: [], optional: true }),
      node({ stage: "quality", state: "unavailable", reason_code: "quality_unavailable", depends_on: ["baseline_profile"], evidence_refs: [] }),
      node({ stage: "cleaning_proposal", state: "unavailable", reason_code: "cleaning_proposal_unavailable", depends_on: ["quality"], evidence_refs: [] }),
      node({ stage: "plan", state: "unavailable", reason_code: "plan_unavailable", evidence_refs: [] }),
    ],
    next_action: { kind: "capability_unavailable", stage: "quality", reason_code: "quality_unavailable" },
    ...overrides,
  };
}

function response(body: unknown, status = 200, headers: HeadersInit = { "content-type": "application/json" }) {
  return new Response(JSON.stringify(body), { status, headers });
}

function renderPanel(fetchMock: typeof fetch, result = workflow()) {
  vi.stubGlobal("fetch", fetchMock);
  const router = createMemoryRouter(
    [{ path: "/p/:pid/datasets/:did/versions/:vid", element: (
      <DatasetVersionWorkflowPanel
        datasetId={datasetId}
        projectId={projectId}
        sourceId={sourceId}
        versionId={versionId}
      />
    ) }],
    { initialEntries: [`/p/${projectId}/datasets/${datasetId}/versions/${versionId}`] },
  );
  const queryClient = createAppQueryClient();
  render(<AppProviders client={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { queryClient, router, result };
}

describe("DatasetVersionWorkflowPanel", () => {
  it("loads the exact Project/Dataset/Version workflow and presents persisted evidence safely", async () => {
    const fetchMock = vi.fn(async () => response(workflow()));
    renderPanel(fetchMock);

    expect(await screen.findByRole("heading", { name: "Canonical data" })).toBeInTheDocument();
    expect(screen.getByText("Done · baseline")).toBeInTheDocument();
    expect(screen.getByText("Independent Extended Profile runs are not available yet.")).toBeInTheDocument();
    expect(screen.getByText("Quality checks are not available yet.")).toBeInTheDocument();
    expect(screen.getByText("Quality is not available yet.")).toBeInTheDocument();
    expect(screen.getByText("Cleaning proposals are not available yet.")).toBeInTheDocument();
    expect(screen.getByText("Persisted Plan and approval workflows are not available yet.")).toBeInTheDocument();
    expect(screen.getByText(/Evidence: Dataset Version record, Validated Parquet artifact/)).toBeInTheDocument();
    expect(screen.getByText(/Depends on: Canonical data/)).toBeInTheDocument();
    expect(screen.getAllByText(/Version scoped/)).toHaveLength(7);
    expect(screen.getByText("Next action").nextElementSibling).toHaveTextContent("Quality is not available yet.");
    expect(screen.queryByRole("button", { name: /Run Quality|Start Explore|Approve Plan/i })).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(workflowPath, expect.objectContaining({ method: "GET" }));
    expect(queryKeys.datasetVersionWorkflow(projectId, datasetId, versionId)).toEqual([
      "project", projectId, "dataset", datasetId, "version", versionId, "workflow",
    ]);
  });

  it.each([
    ["unavailable", "Not available yet"],
    ["blocked", "Blocked by a prerequisite"],
    ["ready", "Ready"],
    ["running", "Running"],
    ["done", "Done"],
    ["failed", "Needs attention"],
    ["cancelled", "Cancelled"],
  ] as const)("renders the closed label for workflow state %s", async (state, label) => {
    const data = workflow({ nodes: [node({ state, reason_code: null })] });
    renderPanel(vi.fn(async () => response(data)), data);
    expect(await screen.findByText(label)).toBeInTheDocument();
    if (state === "cancelled") expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  it("shows waiting for you only for a ready node selected with a verified local action", async () => {
    const route = `/p/${projectId}/sources`;
    const data = workflow({
      nodes: [node({ state: "ready", reason_code: null })],
      next_action: {
        kind: "add_source",
        stage: "canonical",
        action: { kind: "open_sources", route },
      },
    });
    renderPanel(vi.fn(async () => response(data)), data);
    expect(await screen.findByText("Waiting for you")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Sources" })).toHaveAttribute("href", route);
  });

  it("does not say waiting for you when a ready node is not the selected next action", async () => {
    cleanup();
    const unselected = workflow({
      nodes: [node({ state: "ready", reason_code: null })],
      next_action: { kind: "capability_unavailable", stage: "quality" },
    });
    const fetchMock = vi.fn(async () => response(unselected));
    renderPanel(fetchMock, unselected);
    expect(await screen.findByText("Ready")).toBeInTheDocument();
  });

  it("keeps optional Explore out of the required next-action area", async () => {
    const data = workflow({
      nodes: [node({ stage: "explore", state: "ready", reason_code: "explore_unavailable", optional: true })],
      next_action: { kind: "capability_unavailable", stage: "explore", reason_code: "explore_unavailable" },
    });
    renderPanel(vi.fn(async () => response(data)), data);
    expect(await screen.findByRole("heading", { name: "Explore" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Next action" })).not.toBeInTheDocument();
    expect(screen.queryByText(/^Next: Explore/)).not.toBeInTheDocument();
    expect(screen.getByText("Ready")).toBeInTheDocument();
  });

  it("uses safe fallbacks for unknown states, reason codes, dependencies, and action routes", async () => {
    const unknownNode = node({
      state: "future_state" as WorkflowNode["state"],
      reason_code: "unexpected/private/path" as WorkflowNode["reason_code"],
      depends_on: ["future_stage"] as unknown as WorkflowNode["depends_on"],
      action: { kind: "open_sources", route: "https://example.invalid/private" },
    });
    const data = workflow({ nodes: [unknownNode], next_action: null });
    renderPanel(vi.fn(async () => response(data)), data);
    expect(await screen.findByText("Status unavailable")).toBeInTheDocument();
    expect(screen.getByText("No safe reason details are available.")).toBeInTheDocument();
    expect(screen.getByText("Depends on: Prerequisite")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain("future_state");
    expect(document.body.textContent).not.toContain("unexpected/private/path");
    expect(document.body.textContent).not.toContain("https://example.invalid");
  });

  it("shows an empty result without inventing workflow stages", async () => {
    const data = workflow({ nodes: [], next_action: null });
    renderPanel(vi.fn(async () => response(data)), data);
    expect(await screen.findByText("No workflow status is available for this Version.")).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("renders loading before the request completes", async () => {
    let resolve!: (value: Response) => void;
    const fetchMock = vi.fn(() => new Promise<Response>((done) => { resolve = done; }));
    renderPanel(fetchMock);
    expect(screen.getByRole("status")).toHaveTextContent("Loading Version workflow");
    resolve(response(workflow()));
    expect(await screen.findByRole("heading", { name: "Canonical data" })).toBeInTheDocument();
  });

  it("keeps server error bodies out of the UI and allows explicit retry", async () => {
    const sentinel = "XADB_PRIVATE_WORKFLOW_ERROR_SENTINEL";
    let calls = 0;
    const fetchMock = vi.fn(async () => {
      calls += 1;
      return calls === 1
        ? response({
            type: "about:blank",
            title: "Internal error",
            status: 500,
            code: "INTERNAL_ERROR",
            detail: sentinel,
            instance: "/private/source/path",
            request_id: "synthetic-request",
            retryable: false,
          }, 500, { "content-type": "application/problem+json" })
        : response(workflow());
    });
    renderPanel(fetchMock);
    expect(await screen.findByRole("alert")).toHaveTextContent("Workflow status could not be loaded.");
    expect(document.body.textContent).not.toContain(sentinel);
    for (const element of Array.from(document.querySelectorAll<HTMLElement>("[title], [aria-label]"))) {
      expect(element.getAttribute("title") ?? "").not.toContain(sentinel);
      expect(element.getAttribute("aria-label") ?? "").not.toContain(sentinel);
    }
    expect(screen.queryByRole("button", { name: /copy/i })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { name: "Canonical data" })).toBeInTheDocument();
    expect(calls).toBe(2);
  });

  it("rejects a workflow response whose Project/Dataset/Version identity does not match the route", async () => {
    const data = workflow({ version_id: "01ARZ3NDEKTSV4RRFFQ69G5FA0" });
    renderPanel(vi.fn(async () => response(data)), data);
    expect(await screen.findByRole("alert")).toHaveTextContent("Workflow status is unavailable for this Dataset Version.");
    expect(document.body.textContent).not.toContain("01ARZ3NDEKTSV4RRFFQ69G5FA0");
  });
});
