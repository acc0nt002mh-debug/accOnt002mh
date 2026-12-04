import { fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, useLocation } from "react-router";
import { describe, expect, it } from "vitest";
import { makeWorkflowResponse, PROJECT_ALPHA_ID } from "../test/factories";
import { WorkflowStepper } from "./WorkflowStepper";

function Location() {
  return <output aria-label="Current route">{useLocation().pathname}</output>;
}

describe("WorkflowStepper source navigation", () => {
  it("links the Intake stage to the Project Sources route", async () => {
    const base = makeWorkflowResponse();
    const workflow = {
      ...base,
      stages: base.stages.map((stage) =>
        stage.stage === "intake"
          ? {
              ...stage,
              next_action: {
                label: "Open Sources",
                route: `/p/${PROJECT_ALPHA_ID}/sources`,
              },
            }
          : stage,
      ),
    };
    const router = createMemoryRouter(
      [
        {
          path: "/p/:pid",
          element: (
            <>
              <WorkflowStepper workflow={workflow} />
              <Location />
            </>
          ),
        },
        { path: "/p/:pid/sources", element: <p>Sources page</p> },
      ],
      { initialEntries: [`/p/${PROJECT_ALPHA_ID}`] },
    );
    render(<RouterProvider router={router} />);

    fireEvent.click(screen.getByRole("link", { name: "Intake" }));
    expect(await screen.findByText("Sources page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/p/${PROJECT_ALPHA_ID}/sources`);
  });
});
