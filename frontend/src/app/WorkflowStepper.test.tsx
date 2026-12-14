import { fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, useLocation } from "react-router";
import { describe, expect, it } from "vitest";
import { makeWorkflowResponse, PROJECT_ALPHA_ID } from "../test/factories";
import { WorkflowStepper } from "./WorkflowStepper";

function Location() {
  return <output aria-label="Current route">{useLocation().pathname}</output>;
}

function renderWorkflow(workflow = makeWorkflowResponse()) {
  const router = createMemoryRouter(
    [
      {
        path: "/p/:pid",
        element: <><WorkflowStepper workflow={workflow} projectId={PROJECT_ALPHA_ID} /><Location /></>,
      },
      { path: "/p/:pid/sources", element: <p>Sources page</p> },
      { path: "/p/:pid/datasets/:did/versions/:vid", element: <p>Dataset Version page</p> },
    ],
    { initialEntries: [`/p/${PROJECT_ALPHA_ID}`] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

describe("Workflow stage details", () => {
  it("does not show the legacy next_stage value as a Project recommendation", () => {
    renderWorkflow(makeWorkflowResponse({ next_stage: "explore" }));

    expect(screen.queryByText(/Next:\s*Explore/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Explore, not started/i })).toBeInTheDocument();
  });

  it("explains an empty intake project and opens the dialog from the stage button", () => {
    renderWorkflow();
    fireEvent.click(screen.getByRole("button", { name: /Intake, not started/i }));
    expect(screen.getByRole("dialog", { name: "Intake" })).toBeInTheDocument();
    expect(screen.getByText("No Source records are available for this stage yet.")).toBeInTheDocument();
    expect(screen.getByText("No Sources yet. Add a Source to begin Intake.")).toBeInTheDocument();
    expect(screen.getByText(/A selected file or a file from a configured import folder/)).toBeInTheDocument();
  });

  it("opens Intake details and links to Sources without starting work", async () => {
    const base = makeWorkflowResponse();
    const workflow = {
      ...base,
      stages: base.stages.map((stage) => stage.stage === "intake"
        ? {
            ...stage,
            status: "needs_attention" as const,
            detail_counts: { sources: 2, stored: 1, failed: 1, receiving: 0, integrity_mismatch: 0 },
            reason_counts: [{ code: "intake_failed" as const, count: 1 }],
            source_details: [{
              source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
              filename: "synthetic-upload.csv",
              intake_status: "failed" as const,
              integrity_status: "unverified" as const,
              duplicate_content: false,
              canonical_status: null,
              latest_valid_version: null,
              upload_job: {
                job_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
                state: "failed" as const,
                stage: "validating" as const,
                phase: null,
                completed: 0,
                total: 1,
                unit: "items" as const,
                failure_stage: null,
                error_category: null,
                error_code: "UPLOAD_FAILED",
                recovered: false,
              },
              conversion_job: null,
              reason_codes: ["intake_failed" as const],
              next_action: { label: "Review intake", route: `/p/${PROJECT_ALPHA_ID}/sources#source-01ARZ3NDEKTSV4RRFFQ69G5FAV` },
            }],
            next_action: { label: "Open Sources", route: `/p/${PROJECT_ALPHA_ID}/sources` },
          }
        : stage),
    };
    const router = renderWorkflow(workflow);

    fireEvent.click(screen.getByRole("button", { name: /Intake, needs attention/i }));
    expect(screen.getByRole("dialog", { name: "Intake" })).toBeInTheDocument();
    expect(screen.getByText("Failed intake attempts")).toBeInTheDocument();
    expect(screen.getByText(/Review the upload attempt below/)).toBeInTheDocument();
    expect(screen.getByText("The operation could not be completed. Review its safe workflow status.")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("UPLOAD_FAILED");
    fireEvent.click(screen.getByRole("link", { name: "Open Sources" }));
    expect(await screen.findByText("Sources page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/p/${PROJECT_ALPHA_ID}/sources`);
  });

  it("shows per-Source conversion state, safe failure codes, and a version link", () => {
    const base = makeWorkflowResponse();
    const workflow = {
      ...base,
      stages: base.stages.map((stage) => stage.stage === "canonical"
        ? {
            ...stage,
            status: "needs_attention" as const,
            detail_counts: { stored_sources: 1, sources_with_valid_versions: 1, sources_without_valid_versions: 0, active_conversions: 0, failed_conversions: 1 },
            reason_counts: [{ code: "conversion_failed" as const, count: 1 }],
            source_details: [{
              source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
              filename: "synthetic.csv",
              intake_status: "stored" as const,
              integrity_status: "verified" as const,
              duplicate_content: false,
              canonical_status: "needs_attention" as const,
              latest_valid_version: {
                dataset_id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
                version_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
                version_number: 2,
                row_count: 45000,
                column_count: 14,
              },
              conversion_job: {
                job_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
                state: "failed" as const,
                stage: "converting" as const,
                phase: "schema_census" as const,
                completed: 0,
                total: 0,
                unit: "rows" as const,
                failure_stage: "schema_census" as const,
                error_category: "conversion" as const,
                error_code: "CONVERSION_FAILED",
                recovered: false,
              },
              reason_codes: ["conversion_failed" as const],
              next_action: { label: "Review conversion", route: `/p/01ARZ3NDEKTSV4RRFFQ69G5FAV/sources#source-01ARZ3NDEKTSV4RRFFQ69G5FAV` },
            }],
          }
        : stage),
    };
    renderWorkflow(workflow);

    fireEvent.click(screen.getByRole("button", { name: /Canonical data, needs attention/i }));
    expect(screen.getByText("synthetic.csv")).toBeInTheDocument();
    expect(screen.getByText("Conversion stopped during infer schema.")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("CONVERSION_FAILED");
    expect(document.body.textContent).not.toContain("schema_census");
    expect(screen.getByText(/Version 2 · 45,000 rows · 14 columns/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Dataset Version" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/datasets/01ARZ3NDEKTSV4RRFFQ69G5FAV/versions/01ARZ3NDEKTSV4RRFFQ69G5FAW`,
    );
    expect(document.body.textContent).not.toContain("sha256");
    expect(document.body.textContent).not.toContain("stored_rel_path");
  });

  it("uses the shared Job presentation in Workflow and suppresses a queued Job's previous phase", () => {
    const base = makeWorkflowResponse();
    const workflow = {
      ...base,
      stages: base.stages.map((stage) => stage.stage === "canonical"
        ? {
            ...stage,
            status: "running" as const,
            source_details: [{
              source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
              filename: "synthetic.csv",
              intake_status: "stored" as const,
              integrity_status: "verified" as const,
              duplicate_content: false,
              canonical_status: "running" as const,
              latest_valid_version: null,
              conversion_job: {
                job_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
                state: "queued" as const,
                stage: "converting" as const,
                phase: "schema_census" as const,
                completed: 8,
                total: 14,
                unit: "rows" as const,
                failure_stage: null,
                error_category: null,
                error_code: null,
                recovered: false,
              },
              reason_codes: ["conversion_in_progress" as const],
              next_action: { label: "Open Sources", route: `/p/${PROJECT_ALPHA_ID}/sources` },
            }],
          }
        : stage),
    };
    renderWorkflow(workflow);

    fireEvent.click(screen.getByRole("button", { name: /Canonical data, running/i }));
    expect(screen.getByText(/Latest conversion: Waiting for a worker/)).toBeInTheDocument();
    expect(screen.queryByText(/schema census|8 of 14/)).not.toBeInTheDocument();
  });

  it("renders only one Open Dataset Version action when the next action already opens it", () => {
    const base = makeWorkflowResponse();
    const version = {
      dataset_id: "01ARZ3NDEKTSV4RRFFQ69G5FAZ",
      version_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
      version_number: 1,
      row_count: 3,
      column_count: 2,
    };
    const route = `/p/${PROJECT_ALPHA_ID}/datasets/${version.dataset_id}/versions/${version.version_id}`;
    const workflow = {
      ...base,
      stages: base.stages.map((stage) => stage.stage === "canonical"
        ? {
            ...stage,
            status: "done" as const,
            source_details: [{
              source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAY",
              filename: "synthetic.csv",
              intake_status: "stored" as const,
              integrity_status: "verified" as const,
              duplicate_content: false,
              canonical_status: "done" as const,
              latest_valid_version: version,
              conversion_job: null,
              reason_codes: [],
              next_action: { label: "Open Dataset Version", route },
            }],
          }
        : stage),
    };
    renderWorkflow(workflow);

    fireEvent.click(screen.getByRole("button", { name: /Canonical data, done/i }));

    const links = screen.getAllByRole("link", { name: "Open Dataset Version" });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", route);
  });

  it("keeps independent Profile incomplete and explains its distinction from publication profiling", () => {
    renderWorkflow();
    fireEvent.click(screen.getByRole("button", { name: /Profile, not started/i }));
    expect(screen.getByRole("dialog", { name: "Profile" })).toBeInTheDocument();
    expect(screen.getByText(/baseline profile written during publication does not complete/i)).toBeInTheDocument();
    expect(screen.getByText(/There is no operation to start from this stage yet\./)).toBeInTheDocument();
  });

  it("explains that Explore planning is not query execution", () => {
    renderWorkflow();
    fireEvent.click(screen.getByRole("button", { name: /Explore, not started/i }));
    expect(screen.getByText(/local query execution and results are not available/i)).toBeInTheDocument();
    expect(screen.getByText(/No Agent or query is started/i)).toBeInTheDocument();
  });

  it("closes from Escape and restores focus to the selected stage", () => {
    renderWorkflow();
    const profileButton = screen.getByRole("button", { name: /Profile, not started/i });
    profileButton.focus();
    fireEvent.click(profileButton);
    const dialog = screen.getByRole("dialog", { name: "Profile" });
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Profile" })).not.toBeInTheDocument();
    expect(profileButton).toHaveFocus();
  });
});
