import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { makeWorkflowResponse, PROJECT_ALPHA_ID } from "../../test/factories";
import { NextStepCard } from "./NextStepCard";

describe("NextStepCard", () => {
  it("uses structured next_action and ignores the legacy next_stage field", () => {
    const workflow = makeWorkflowResponse({
      next_stage: "explore",
      next_action: {
        kind: "add_source",
        stage: "intake",
        reason_code: "no_source",
        action: { kind: "open_sources", route: `/p/${PROJECT_ALPHA_ID}/sources` },
      },
    });

    render(<MemoryRouter><NextStepCard projectId={PROJECT_ALPHA_ID} workflow={workflow} /></MemoryRouter>);

    expect(screen.getByRole("heading", { name: "Next Action" })).toBeInTheDocument();
    expect(screen.getByText("Add the first Source to this Project.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Sources" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/sources`,
    );
    expect(screen.queryByText(/Next: Explore/i)).not.toBeInTheDocument();
  });

  it("reports a capability as unavailable without inventing an action", () => {
    const workflow = makeWorkflowResponse({
      next_action: { kind: "capability_unavailable", stage: "quality", reason_code: "quality_unavailable" },
    });

    render(<MemoryRouter><NextStepCard projectId={PROJECT_ALPHA_ID} workflow={workflow} /></MemoryRouter>);

    expect(screen.getByText("Quality is not available yet.")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /run|start|create/i })).not.toBeInTheDocument();
  });

  it("uses a safe fallback for an unknown action kind", () => {
    const workflow = makeWorkflowResponse({
      next_action: { kind: "private_action" as never },
    });

    render(<MemoryRouter><NextStepCard projectId={PROJECT_ALPHA_ID} workflow={workflow} /></MemoryRouter>);

    expect(screen.getByText("No supported next action is available.")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("private_action");
  });
});
