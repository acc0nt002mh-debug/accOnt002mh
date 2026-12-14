import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider, useLocation } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AppProviders } from "../providers";
import { makeProjectPage, makeProjectResponse, PROJECT_ALPHA_ID, PROJECT_BETA_ID } from "../../test/factories";
import { createMockFetch } from "../../test/mockFetch";
import { SessionSwitcher } from "./SessionSwitcher";

function CurrentLocation() {
  const location = useLocation();
  return <output aria-label="Current URL">{location.pathname}</output>;
}

function renderSwitcher(fetchRoutes: Parameters<typeof createMockFetch>[0]) {
  const project = makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha" });
  const router = createMemoryRouter(
    [
      {
        path: "/p/:pid",
        element: (
          <>
            <SessionSwitcher project={project} />
            <CurrentLocation />
          </>
        ),
      },
      { path: "/", element: <CurrentLocation /> },
    ],
    { initialEntries: [`/p/${PROJECT_ALPHA_ID}`] },
  );
  const fetchMock = createMockFetch(fetchRoutes);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { fetchMock, router };
}

function activeSessionsRoute() {
  return {
    "GET /api/v1/projects?status=active&limit=50": {
      body: makeProjectPage([
        makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha" }),
        makeProjectResponse({ id: PROJECT_BETA_ID, name: "Beta" }),
      ]),
    },
  };
}

describe("SessionManagementModal", () => {
  it("traps keyboard focus, closes on Escape, and restores focus to the switcher", async () => {
    renderSwitcher(activeSessionsRoute());
    const user = userEvent.setup();
    const trigger = screen.getByRole("button", { name: "Current Project: Alpha" });
    await user.click(trigger);
    const dialog = await screen.findByRole("dialog", { name: "Projects" });
    const closeButton = screen.getByRole("button", { name: "Close Projects" });

    await waitFor(() => expect(closeButton).toHaveFocus());
    fireEvent.keyDown(closeButton, { key: "Tab", shiftKey: true });
    expect(screen.getByRole("button", { name: "+ New Project" })).toHaveFocus();
    fireEvent.keyDown(screen.getByRole("button", { name: "+ New Project" }), { key: "Tab" });
    expect(closeButton).toHaveFocus();
    fireEvent.keyDown(dialog, { key: "Escape" });

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("switches the URL to the selected Project and closes the dialog", async () => {
    const { router } = renderSwitcher(activeSessionsRoute());
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Current Project: Alpha" }));
    await user.click(await screen.findByRole("link", { name: "Beta" }));

    expect(router.state.location.pathname).toBe(`/p/${PROJECT_BETA_ID}`);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("requires confirmation before archiving and returns Home after archiving the active Project", async () => {
    const { fetchMock, router } = renderSwitcher({
      ...activeSessionsRoute(),
      [`PATCH /api/v1/projects/${PROJECT_ALPHA_ID}`]: {
        body: makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha", status: "archived" }),
      },
    });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Current Project: Alpha" }));
    await user.click(await screen.findByRole("button", { name: "Archive Alpha" }));
    expect(
      screen.getByText("Archive Project? Its Sources and workflow history remain stored and it can be restored."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(fetchMock.mock.calls.some((call) => (call[1]?.method ?? "GET") === "PATCH")).toBe(false);

    await user.click(screen.getByRole("button", { name: "Archive Alpha" }));
    await user.click(screen.getByRole("button", { name: "Archive" }));

    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(fetchMock.mock.calls.filter((call) => call[1]?.method === "PATCH")).toHaveLength(1);
  });
});
