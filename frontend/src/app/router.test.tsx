import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { makeHealthResponse, makeProjectNotFoundProblem, makeProjectPage, makeProjectResponse, makeSystemInfoResponse, makeWorkflowResponse, PROJECT_ALPHA_ID, PROJECT_BETA_ID } from "../test/factories";
import { createMockFetch } from "../test/mockFetch";
import { AppProviders } from "./providers";
import { createAppQueryClient } from "./queryClient";
import { appRoutes } from "./router";

function renderRoute(
  path: string,
  routes: Parameters<typeof createMockFetch>[0],
  storedLayout?: { sidebarWidth: number; sidebarCollapsed: boolean; activityId: "sessions" | "workflow" },
) {
  if (storedLayout) {
    window.localStorage.setItem("xadb.ui.v1", JSON.stringify(storedLayout));
  } else {
    window.localStorage.removeItem("xadb.ui.v1");
  }
  const router = createMemoryRouter(appRoutes, { initialEntries: [path] });
  const fetchMock = createMockFetch(routes);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <AppProviders client={createAppQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { router, fetchMock };
}

function projectRoutes(projects = [makeProjectResponse()]) {
  return {
    "GET /api/v1/projects?status=active&limit=50": { body: makeProjectPage(projects) },
    "GET /api/v1/projects?status=archived&limit=50": { body: makeProjectPage() },
    [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: { body: makeProjectResponse() },
    [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/workflow`]: { body: makeWorkflowResponse() },
  };
}

describe("application routes", () => {
  it("opens Home at / and shows the first-run state", async () => {
    renderRoute("/", {
      "GET /api/v1/projects?status=active&limit=50": { body: makeProjectPage() },
      "GET /api/v1/projects?status=archived&limit=50": { body: makeProjectPage() },
    });

    expect(await screen.findByRole("heading", { name: "Home" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Start your first session" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Session name" })).toBeInTheDocument();
  });

  it("filters loaded active sessions case-insensitively, clears the filter, and shows no matches", async () => {
    const alpha = makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha Studio" });
    const beta = makeProjectResponse({ id: PROJECT_BETA_ID, name: "Beta Lab" });
    renderRoute("/", projectRoutes([alpha, beta]));
    const user = userEvent.setup();

    expect(await screen.findByRole("link", { name: "Alpha Studio" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Beta Lab" })).toBeInTheDocument();
    const search = screen.getByRole("searchbox", { name: "Search sessions" });
    expect(search).toHaveAttribute("placeholder", "Search loaded sessions");
    await user.type(search, "aLPHa");

    expect(screen.getByRole("link", { name: "Alpha Studio" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Beta Lab" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear session search" }));
    expect(screen.getByRole("link", { name: "Beta Lab" })).toBeInTheDocument();

    await user.type(search, "not loaded");
    expect(await screen.findByRole("heading", { name: "No matching sessions" })).toBeInTheDocument();
    expect(screen.getByText(/currently loaded on this page/)).toBeInTheDocument();
  });

  it("contains a long continuous search and safely renders its no-match description", async () => {
    const alpha = makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha Studio" });
    renderRoute("/", projectRoutes([alpha]));
    const user = userEvent.setup();
    const search = await screen.findByRole("searchbox", { name: "Search sessions" });
    const sidebar = screen.getByRole("complementary", { name: "Sessions sidebar" });
    const initialSidebarWidth = sidebar.style.getPropertyValue("--sidebar-width");
    const longQuery = "x".repeat(600);

    await user.click(search);
    await user.paste(longQuery);

    const description = await screen.findByText(
      `No loaded active sessions match “${longQuery}”. Clear your search or try a different name.`,
    );
    expect(search).toHaveValue(longQuery);
    expect(sidebar.style.getPropertyValue("--sidebar-width")).toBe(initialSidebarWidth);
    expect(description.parentElement).toHaveClass("empty-state");
    expect(screen.queryByRole("link", { name: "Alpha Studio" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear session search" }));
    expect(search).toHaveValue("");
    expect(screen.getByRole("link", { name: "Alpha Studio" })).toBeInTheDocument();
  });

  it("navigates from Sessions to Home and focuses the creation field", async () => {
    const { router } = renderRoute(`/p/${PROJECT_ALPHA_ID}`, projectRoutes());
    const user = userEvent.setup();

    expect(await screen.findByRole("heading", { name: "Alpha" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Create session" }));
    const name = await screen.findByRole("textbox", { name: "Session name" });

    await waitFor(() => expect(name).toHaveFocus());
    expect(router.state.location.pathname).toBe("/");
    expect(router.state.location.state).toBeNull();
  });

  it("closes and reopens the Sessions sidebar from the Activity Bar", async () => {
    renderRoute("/", projectRoutes([]));
    const user = userEvent.setup();

    expect(await screen.findByRole("heading", { name: "Sessions" })).toBeInTheDocument();
    expect(screen.getByRole("complementary", { name: "Sessions sidebar" })).toBeInTheDocument();
    const closeSidebar = screen.getByRole("button", { name: "Close sidebar" });
    const sessionsActivity = screen.getByRole("button", { name: "Sessions" });
    expect(closeSidebar).toHaveAttribute("title", "Close sidebar");
    sessionsActivity.focus();
    await user.tab();
    expect(closeSidebar).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("complementary", { name: "Sessions sidebar" })).not.toBeInTheDocument();
    expect(sessionsActivity).toHaveAttribute("aria-expanded", "false");

    await user.click(sessionsActivity);
    expect(screen.getByRole("complementary", { name: "Sessions sidebar" })).toBeInTheDocument();
  });

  it("closes and reopens the Workflow sidebar without bypassing availability gating", async () => {
    const { fetchMock } = renderRoute(
      `/p/${PROJECT_ALPHA_ID}`,
      projectRoutes(),
      { sidebarWidth: 280, sidebarCollapsed: false, activityId: "workflow" },
    );
    const user = userEvent.setup();

    expect(await screen.findByRole("list", { name: "Project workflow stages" })).toBeInTheDocument();
    const workflowButton = screen.getByRole("button", { name: "Workflow" });
    expect(workflowButton).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "Close sidebar" }));
    expect(screen.queryByRole("complementary", { name: "Workflow sidebar" })).not.toBeInTheDocument();
    expect(workflowButton).toHaveAttribute("aria-expanded", "false");

    await user.click(workflowButton);
    expect(await screen.findByRole("complementary", { name: "Workflow sidebar" })).toBeInTheDocument();
    expect(await screen.findByRole("list", { name: "Project workflow stages" })).toBeInTheDocument();
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes(`/projects/${PROJECT_ALPHA_ID}/workflow`))).toHaveLength(1);
  });

  it("uses Next page for URL-backed archived pagination and supports browser Back and Forward", async () => {
    const cursor = "next-page-token";
    const { router, fetchMock } = renderRoute("/?tab=home", {
      "GET /api/v1/projects?status=active&limit=50": { body: makeProjectPage() },
      "GET /api/v1/projects?status=archived&limit=50": {
        body: {
          ...makeProjectPage([makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha", status: "archived" })]),
          next_cursor: cursor,
        },
      },
      [`GET /api/v1/projects?status=archived&limit=50&cursor=${encodeURIComponent(cursor)}`]: {
        body: makeProjectPage([makeProjectResponse({ id: PROJECT_BETA_ID, name: "Beta", status: "archived" })]),
      },
    });

    expect(await screen.findByRole("link", { name: "Alpha" })).toBeInTheDocument();
    const nextPage = await screen.findByRole("button", { name: "Next page" });
    await userEvent.click(nextPage);
    expect(router.state.location.search).toContain(`archived_cursor=${encodeURIComponent(cursor)}`);
    expect(await screen.findByRole("link", { name: "Beta" })).toBeInTheDocument();
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes("cursor=next-page-token"))).toBe(true);

    await router.navigate(-1);
    expect(await screen.findByRole("link", { name: "Alpha" })).toBeInTheDocument();
    await router.navigate(1);
    expect(await screen.findByRole("link", { name: "Beta" })).toBeInTheDocument();
  });

  it("does not show the first-run state for an empty archived cursor page", async () => {
    renderRoute("/?archived_cursor=cursor-token", {
      "GET /api/v1/projects?status=active&limit=50": { body: makeProjectPage() },
      "GET /api/v1/projects?status=archived&limit=50&cursor=cursor-token": {
        body: makeProjectPage(),
      },
    });

    expect(await screen.findByRole("heading", { name: "Home" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "No archived sessions on this page" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Start your first session" })).not.toBeInTheDocument();
  });

  it("keeps /system directly reachable with system diagnostics", async () => {
    renderRoute("/system", {
      ...projectRoutes([]),
      "GET /api/v1/health": { body: makeHealthResponse() },
      "GET /api/v1/system/info": {
        body: makeSystemInfoResponse({ app_version: "mocked-backend-version" }),
      },
    });

    expect(await screen.findByRole("heading", { name: "System status" })).toBeInTheDocument();
    expect(await screen.findByText("mocked-backend-version")).toBeInTheDocument();
  });

  it("loads a Project directly from its URL and derives the active session from pid", async () => {
    const { fetchMock } = renderRoute(`/p/${PROJECT_ALPHA_ID}`, projectRoutes());

    expect(await screen.findByRole("heading", { name: "Alpha" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Alpha/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Alpha" })).toHaveAttribute("aria-current", "page");
    expect(await screen.findByRole("heading", { name: "Next step" })).toBeInTheDocument();
    expect(await screen.findByText("Intake")).toBeInTheDocument();
    const workflowButton = screen.getByRole("button", { name: "Workflow" });
    expect(workflowButton).toBeEnabled();
    await userEvent.click(workflowButton);
    expect(await screen.findByRole("list", { name: "Project workflow stages" })).toBeInTheDocument();
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes(`/projects/${PROJECT_ALPHA_ID}/workflow`))).toHaveLength(1);
  });

  it("renders a missing Project at the requested URL without redirecting to Home", async () => {
    const pid = PROJECT_ALPHA_ID;
    const { router } = renderRoute(`/p/${pid}`, {
      ...projectRoutes([]),
      [`GET /api/v1/projects/${pid}`]: {
        status: 404,
        headers: { "content-type": "application/problem+json" },
        body: makeProjectNotFoundProblem(pid),
      },
    });

    expect(await screen.findByRole("heading", { name: "Project not found" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/p/${pid}`);
    expect(screen.queryByRole("heading", { name: "Home" })).not.toBeInTheDocument();
  });

  it("keeps Workflow disabled for an unknown Project and does not request its workflow", async () => {
    const pid = PROJECT_BETA_ID;
    const { fetchMock } = renderRoute(`/p/${pid}`, {
      ...projectRoutes([]),
      [`GET /api/v1/projects/${pid}`]: {
        status: 404,
        headers: { "content-type": "application/problem+json" },
        body: makeProjectNotFoundProblem(pid),
      },
    }, { sidebarWidth: 280, sidebarCollapsed: false, activityId: "workflow" });

    expect(
      await within(screen.getByRole("main")).findByRole("heading", { name: "Project not found" }),
    ).toBeInTheDocument();
    const workflowButton = screen.getByRole("button", { name: "Workflow" });
    expect(workflowButton).toBeDisabled();
    await userEvent.click(workflowButton);
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes(`/projects/${pid}/workflow`))).toBe(false);
  });

  it("shows archived Projects as read-only and reports a restore name conflict", async () => {
    const pid = PROJECT_ALPHA_ID;
    const archived = makeProjectResponse({ id: pid, name: "Archived Alpha", status: "archived" });
    const { fetchMock, router } = renderRoute(`/p/${pid}`, {
      ...projectRoutes([]),
      [`GET /api/v1/projects/${pid}`]: { body: archived },
      [`GET /api/v1/projects/${pid}/workflow`]: { body: makeWorkflowResponse() },
      [`PATCH /api/v1/projects/${pid}`]: {
        status: 409,
        headers: { "content-type": "application/problem+json" },
        body: {
          type: "urn:xadb:error:PROJECT_NAME_TAKEN",
          title: "Project name is taken",
          status: 409,
          code: "PROJECT_NAME_TAKEN",
          detail: "An active Project already uses this name.",
          instance: `/api/v1/projects/${pid}`,
          request_id: "01JTESTREQUEST0000000000000",
          retryable: false,
        },
      },
    });

    expect(await screen.findByRole("heading", { name: "This session is archived and read-only" })).toBeInTheDocument();
    expect(screen.getByText("Archived")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Workflow" })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: "Restore" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("An active Project already uses this name.");
    expect(router.state.location.pathname).toBe(`/p/${pid}`);
    const restoreRequest = fetchMock.mock.calls.find((call) => call[1]?.method === "PATCH");
    expect(JSON.parse(restoreRequest?.[1]?.body?.toString() ?? "{}")).toEqual({ status: "active" });
    expect(new Headers(restoreRequest?.[1]?.headers).get("X-XADB-Client")).toBe("web");
  });

  it("switches Projects through URLs and supports browser Back and Forward", async () => {
    const alpha = makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha" });
    const beta = makeProjectResponse({ id: PROJECT_BETA_ID, name: "Beta" });
    const { router } = renderRoute(`/p/${PROJECT_ALPHA_ID}`, {
      "GET /api/v1/projects?status=active&limit=50": { body: makeProjectPage([alpha, beta]) },
      "GET /api/v1/projects?status=archived&limit=50": { body: makeProjectPage() },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: { body: alpha },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/workflow`]: { body: makeWorkflowResponse() },
      [`GET /api/v1/projects/${PROJECT_BETA_ID}`]: { body: beta },
      [`GET /api/v1/projects/${PROJECT_BETA_ID}/workflow`]: { body: makeWorkflowResponse() },
    });

    expect(await screen.findByRole("heading", { name: "Alpha" })).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("link", { name: "Beta" }));
    expect(await screen.findByRole("heading", { name: "Beta" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/p/${PROJECT_BETA_ID}`);

    await router.navigate(-1);
    expect(await screen.findByRole("heading", { name: "Alpha" })).toBeInTheDocument();
    await router.navigate(1);
    expect(await screen.findByRole("heading", { name: "Beta" })).toBeInTheDocument();
  });

  it("opens the Sources page for an existing Project", async () => {
    renderRoute(`/p/${PROJECT_ALPHA_ID}/sources`, {
      ...projectRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/sources?limit=50`]: {
        body: { items: [], next_cursor: null, limit: 50 },
      },
      "GET /api/v1/system/info": { body: makeSystemInfoResponse({ import_roots: [] }) },
    });
    expect(await screen.findByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "No sources yet" })).toBeInTheDocument();
  });
});
