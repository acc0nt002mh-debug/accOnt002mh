import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider, useLocation } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AppProviders } from "../providers";
import { makeProjectPage, makeProjectResponse, PROJECT_ALPHA_ID, PROJECT_BETA_ID } from "../../test/factories";
import { createMockFetch } from "../../test/mockFetch";
import { TopBar } from "./TopBar";

function Location() {
  const location = useLocation();
  return <output aria-label="Current URL">{location.pathname}</output>;
}

function renderAt(path: string, routes: Parameters<typeof createMockFetch>[0]) {
  const router = createMemoryRouter(
    [
      { path: "/", element: <><TopBar /><Location /></> },
      { path: "/p/:pid", element: <><TopBar /><Location /></> },
      { path: "/p/:pid/sources", element: <><TopBar /><Location /></> },
    ],
    { initialEntries: [path] },
  );
  vi.stubGlobal("fetch", createMockFetch(routes));
  render(
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return router;
}

describe("TopBar", () => {
  it("keeps Project selection available on Home and opens the Project list", async () => {
    renderAt("/", {
      "GET /api/v1/projects?status=active&limit=50": {
        body: makeProjectPage([
          makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha" }),
          makeProjectResponse({ id: PROJECT_BETA_ID, name: "Beta" }),
        ]),
      },
    });
    const user = userEvent.setup();

    expect(screen.getByRole("banner")).toHaveTextContent("X-AgenticDB");
    expect(screen.getByRole("link", { name: "X-AgenticDB home" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toHaveTextContent("Projects");
    await user.click(screen.getByRole("button", { name: "Select Project" }));
    expect(await screen.findByRole("dialog", { name: "Projects" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Alpha" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}`,
    );
  });

  it("shows Project and page breadcrumbs on a Project route", async () => {
    const project = makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha Studio" });
    renderAt(`/p/${PROJECT_ALPHA_ID}/sources`, {
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: { body: project },
    });

    const breadcrumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(await screen.findByRole("link", { name: "Alpha Studio" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}`,
    );
    expect(breadcrumb).toHaveTextContent("Projects");
    expect(breadcrumb).toHaveTextContent("Alpha Studio");
    expect(breadcrumb).toHaveTextContent("Sources");
    expect(screen.getByRole("button", { name: "Current Project: Alpha Studio" })).toBeInTheDocument();
  });
});
