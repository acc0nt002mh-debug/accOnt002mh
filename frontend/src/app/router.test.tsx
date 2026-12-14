import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { makeHealthResponse, makeProjectNotFoundProblem, makeProjectPage, makeProjectResponse, makeSystemInfoResponse, makeWorkflowResponse, PROJECT_ALPHA_ID, PROJECT_BETA_ID } from "../test/factories";
import { createMockFetch } from "../test/mockFetch";
import { AppProviders } from "./providers";
import { createAppQueryClient } from "./queryClient";
import { appRoutes } from "./router";
import type { JobOut, SourceOut } from "../api/contracts";

const routeSource: SourceOut = {
  id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
  project_id: PROJECT_ALPHA_ID,
  original_name: "existing.csv",
  size_bytes: 18,
  sha256: "c".repeat(64),
  detected_format: "csv",
  imported_via: "upload",
  status: "stored",
  integrity_status: "unverified",
  verified_at: null,
  duplicate_of: null,
  created_at: "2026-12-04T00:00:00Z",
};

const routeDataset = {
  id: "01ARZ3NDEKTSV4RRFFQ69G5FAY",
  project_id: PROJECT_ALPHA_ID,
  name: "Router Dataset",
  description: null,
  created_at: "2026-12-04T00:00:00Z",
  version_count: 1,
};

function routeJob(state: "running" | "succeeded" | "failed"): JobOut {
  const succeeded = state === "succeeded";
  return {
    id: "01ARZ3NDEKTSV4RRFFQ69G5FAZ",
    project_id: PROJECT_ALPHA_ID,
    source_id: routeSource.id,
    dataset_id: routeDataset.id,
    kind: "source_conversion",
    state,
    progress: {
      stage: succeeded ? "publishing" : "converting",
      completed: succeeded ? 2 : 0,
      total: 2,
      unit: "items",
    },
    ...(state === "running" ? { phase: "raw_text_writing" as const } : {}),
    ...(succeeded ? { phase: "publication" as const } : {}),
    result: succeeded
      ? {
          dataset_id: "01ARZ3NDEKTSV4RRFFQ69G5FAY",
          dataset_version_id: "01ARZ3NDEKTSV4RRFFQ69G5FAX",
          row_count: 3,
        }
      : null,
    error_code: state === "failed" ? "CONVERSION_FAILED" : null,
    attempt: 1,
    created_at: "2026-12-04T00:00:00Z",
    updated_at: "2026-12-04T00:00:01Z",
    started_at: "2026-12-04T00:00:00Z",
    finished_at: state === "running" ? null : "2026-12-04T00:00:01Z",
    last_event_id: 3,
  };
}

function renderRoute(
  path: string,
  routes: Parameters<typeof createMockFetch>[0],
  storedLayout?: { sidebarWidth: number; sidebarCollapsed: boolean; activityId: "sessions" | "workflow" },
  fetchImpl?: ReturnType<typeof createMockFetch>,
) {
  if (storedLayout) {
    window.localStorage.setItem("xadb.ui.v1", JSON.stringify(storedLayout));
  } else {
    window.localStorage.removeItem("xadb.ui.v1");
  }
  const router = createMemoryRouter(appRoutes, { initialEntries: [path] });
  const fetchMock = fetchImpl ?? createMockFetch(routes);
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
    [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [], limit: 50 } },
    [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/datasets`]: { body: [] },
  };
}

describe("application routes", () => {
  it("opens Home at / and shows the first-run state", async () => {
    renderRoute("/", {
      "GET /api/v1/projects?status=active&limit=50": { body: makeProjectPage() },
      "GET /api/v1/projects?status=archived&limit=50": { body: makeProjectPage() },
    });

    const main = screen.getByRole("main");
    expect(await within(main).findByRole("heading", { name: "Projects" })).toBeInTheDocument();
    expect(await within(main).findByRole("heading", { name: "No active Projects yet" })).toBeInTheDocument();
    expect(within(main).getByRole("textbox", { name: "Project name" })).toBeInTheDocument();
  });

  it("filters loaded active Projects case-insensitively, clears the filter, and shows no matches", async () => {
    const alpha = makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha Studio" });
    const beta = makeProjectResponse({ id: PROJECT_BETA_ID, name: "Beta Lab" });
    renderRoute("/", projectRoutes([alpha, beta]));
    const user = userEvent.setup();

    expect(await screen.findByRole("link", { name: "Alpha Studio" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Beta Lab" })).toBeInTheDocument();
    const search = screen.getByRole("searchbox", { name: "Search Projects" });
    expect(search).toHaveAttribute("placeholder", "Search loaded Projects");
    await user.type(search, "aLPHa");

    expect(screen.getByRole("link", { name: "Alpha Studio" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Beta Lab" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear Project search" }));
    expect(screen.getByRole("link", { name: "Beta Lab" })).toBeInTheDocument();

    await user.type(search, "not loaded");
    expect(await screen.findByRole("heading", { name: "No matching Projects" })).toBeInTheDocument();
    expect(screen.getByText(/currently loaded on this page/)).toBeInTheDocument();
  });

  it("contains a long continuous search and safely renders its no-match description", async () => {
    const alpha = makeProjectResponse({ id: PROJECT_ALPHA_ID, name: "Alpha Studio" });
    renderRoute("/", projectRoutes([alpha]));
    const user = userEvent.setup();
    const search = await screen.findByRole("searchbox", { name: "Search Projects" });
    const sidebar = screen.getByRole("complementary", { name: "Projects sidebar" });
    const initialSidebarWidth = sidebar.style.getPropertyValue("--sidebar-width");
    const longQuery = "x".repeat(600);

    await user.click(search);
    await user.paste(longQuery);

    const description = await screen.findByText(
      `No loaded active Projects match “${longQuery}”. Clear your search or try a different name.`,
    );
    expect(search).toHaveValue(longQuery);
    expect(sidebar.style.getPropertyValue("--sidebar-width")).toBe(initialSidebarWidth);
    expect(description.parentElement).toHaveClass("empty-state");
    expect(screen.queryByRole("link", { name: "Alpha Studio" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear Project search" }));
    expect(search).toHaveValue("");
    expect(screen.getByRole("link", { name: "Alpha Studio" })).toBeInTheDocument();
  });

  it("navigates from Projects to Home and focuses the creation field", async () => {
    const { router } = renderRoute(`/p/${PROJECT_ALPHA_ID}`, projectRoutes());
    const user = userEvent.setup();

    expect(await screen.findByRole("heading", { name: "Alpha" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Create Project" }));
    const name = await screen.findByRole("textbox", { name: "Project name" });

    await waitFor(() => expect(name).toHaveFocus());
    expect(router.state.location.pathname).toBe("/");
    expect(router.state.location.state).toBeNull();
  });

  it("closes and reopens the Projects sidebar from the Activity Bar", async () => {
    renderRoute("/", projectRoutes([]));
    const user = userEvent.setup();

    const projectsSidebar = screen.getByRole("complementary", { name: "Projects sidebar" });
    expect(await within(projectsSidebar).findByRole("heading", { name: "Projects" })).toBeInTheDocument();
    const closeSidebar = screen.getByRole("button", { name: "Close sidebar" });
    const projectsActivity = screen.getByRole("button", { name: "Projects" });
    expect(closeSidebar).toHaveAttribute("title", "Close sidebar");
    projectsActivity.focus();
    await user.tab();
    expect(closeSidebar).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("complementary", { name: "Projects sidebar" })).not.toBeInTheDocument();
    expect(projectsActivity).toHaveAttribute("aria-expanded", "false");

    await user.click(projectsActivity);
    expect(screen.getByRole("complementary", { name: "Projects sidebar" })).toBeInTheDocument();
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

    expect(await within(screen.getByRole("main")).findByRole("heading", { name: "Projects" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "No archived Projects on this page" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "No active Projects yet" })).not.toBeInTheDocument();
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

  it("loads a Project directly from its URL and derives the active Project from pid", async () => {
    const { fetchMock } = renderRoute(`/p/${PROJECT_ALPHA_ID}`, projectRoutes());

    expect(await screen.findByRole("heading", { name: "Alpha" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Alpha/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Sources" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/sources`,
    );
    expect(screen.getByText("No Sources have been added to this Project yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Alpha" })).toHaveAttribute("aria-current", "page");
    expect(await screen.findByRole("heading", { name: "Next Action" })).toBeInTheDocument();
    expect(await screen.findByText("Project next action is unavailable in this workflow response.")).toBeInTheDocument();
    const workflowButton = screen.getByRole("button", { name: "Workflow" });
    expect(workflowButton).toBeEnabled();
    await userEvent.click(workflowButton);
    expect(await screen.findByRole("list", { name: "Project workflow stages" })).toBeInTheDocument();
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes(`/projects/${PROJECT_ALPHA_ID}/workflow`))).toHaveLength(1);
  });

  it("uses the Project Jobs query once for active operations and never recommends legacy Explore", async () => {
    const runningJob = routeJob("running");
    const workflow = makeWorkflowResponse({
      next_stage: "explore",
      datasets: [{
        dataset_id: routeDataset.id,
        name: routeDataset.name,
        version_count: 0,
        latest_valid_version: null,
        latest_valid_nodes: [],
        last_activity: "2026-12-04T00:00:00Z",
        attention_state: "none",
        attention_version_id: null,
        attention_stage: null,
        attention_reason_code: null,
        latest_operation: {
          job_id: runningJob.id,
          source_id: routeSource.id,
          state: "running",
          stage: "converting",
          phase: "raw_text_writing",
          recovered: false,
        },
      }],
      next_action: {
        kind: "wait_for_job",
        dataset_id: routeDataset.id,
        source_id: routeSource.id,
        job_id: runningJob.id,
        stage: "canonical",
        reason_code: "conversion_in_progress",
      },
    });
    const { fetchMock } = renderRoute(`/p/${PROJECT_ALPHA_ID}`, {
      ...projectRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/workflow`]: { body: workflow },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [runningJob], limit: 50 } },
    });

    const operations = await screen.findByRole("region", { name: "Active Operations" });
    expect(within(operations).getByText("Dataset Version conversion")).toBeInTheDocument();
    expect(within(operations).getByRole("status")).toHaveTextContent("Running · Stage raw text");
    expect(within(operations).getByRole("link", { name: "View conversion progress" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/sources#source-${routeSource.id}`,
    );
    expect(screen.getByText(/Dataset Version conversion for Router Dataset/)).toBeInTheDocument();
    expect(screen.queryByText(/Next:\s*Explore/i)).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes(`/projects/${PROJECT_ALPHA_ID}/jobs`))).toHaveLength(1);
  });

  it("does not turn a failed workflow request into an empty Dataset list", async () => {
    renderRoute(`/p/${PROJECT_ALPHA_ID}`, {
      ...projectRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/workflow`]: { status: 500, body: { detail: "synthetic failure" } },
    });

    expect(await screen.findByRole("heading", { name: "Workflow unavailable" }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByText("No Datasets have been created in this Project yet.")).not.toBeInTheDocument();
  });

  it("shows Project counts and removes the empty Sources message when Sources exist", async () => {
    const project = makeProjectResponse({
      name: "Synthetic telemetry",
      counts: { sources: 2, datasets: 1, valid_versions: 1 },
    });
    renderRoute(`/p/${PROJECT_ALPHA_ID}`, {
      ...projectRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: { body: project },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/workflow`]: { body: makeWorkflowResponse({ next_action: null }) },
    });

    expect(await screen.findByRole("heading", { name: "Synthetic telemetry" })).toBeInTheDocument();
    const summary = screen.getByRole("region", { name: "Project summary" });
    expect(within(summary).getByText("Sources").parentElement).toHaveTextContent("2");
    expect(within(summary).getByText("Datasets").parentElement).toHaveTextContent("1");
    expect(within(summary).getByText("Valid versions").parentElement).toHaveTextContent("1");
    expect(within(summary).queryByText("No Sources have been added to this Project yet.")).not.toBeInTheDocument();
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

    expect(await screen.findByRole("heading", { name: "This Project is archived and read-only" })).toBeInTheDocument();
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

  it("keeps the Sources page visible while its real route query is loading", async () => {
    const requestedPath = `/p/${PROJECT_ALPHA_ID}/sources`;
    const routes = {
      ...projectRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/sources?limit=50`]: {
        body: { items: [routeSource], next_cursor: null, limit: 50 },
      },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [], limit: 50 } },
      "GET /api/v1/system/info": { body: makeSystemInfoResponse({ import_roots: [] }) },
    };
    const fallbackFetch = createMockFetch(routes);
    let resolveSources!: (response: Response) => void;
    const pendingSources = new Promise<Response>((resolve) => {
      resolveSources = resolve;
    });
    const fetchImpl = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const rawUrl = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (new URL(rawUrl, "http://localhost").pathname.endsWith("/sources")) return pendingSources;
      return fallbackFetch(input, init);
    });
    renderRoute(requestedPath, routes, undefined, fetchImpl);

    const main = screen.getByRole("main");
    expect(await within(main).findByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(within(main).getByRole("button", { name: "Add sources" })).toBeInTheDocument();
    expect(await within(main).findByText("Loading sources...", { selector: '[role="status"]' })).toBeInTheDocument();

    await act(async () => {
      resolveSources(new Response(JSON.stringify({ items: [routeSource], next_cursor: null, limit: 50 }), {
        headers: { "content-type": "application/json" },
      }));
    });
    expect(await within(main).findByRole("row", { name: /existing\.csv/ })).toBeInTheDocument();
  });

  it("keeps the Sources page heading visible with a real-route API error", async () => {
    const requestedPath = `/p/${PROJECT_ALPHA_ID}/sources?datasetId=${routeDataset.id}`;
    renderRoute(requestedPath, {
      ...projectRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/sources?limit=50`]: {
        status: 503,
        headers: { "content-type": "application/problem+json" },
        body: {
          type: "urn:xadb:error:SOURCES_UNAVAILABLE",
          title: "Sources unavailable",
          status: 503,
          code: "SOURCES_UNAVAILABLE",
          detail: "Sources could not be loaded.",
          instance: `/api/v1/projects/${PROJECT_ALPHA_ID}/sources`,
          request_id: "01JTESTREQUEST0000000000000",
          retryable: true,
        },
      },
      "GET /api/v1/system/info": { body: makeSystemInfoResponse({ import_roots: [] }) },
    });

    const main = screen.getByRole("main");
    expect(await within(main).findByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(within(main).getByRole("button", { name: "Add sources" })).toBeInTheDocument();
    expect(await within(main).findByRole("alert", {}, { timeout: 5_000 })).toHaveTextContent("Sources could not be loaded.");
  });

  it("renders the Sources content inside the real application shell on direct navigation", async () => {
    const requestedPath = `/p/${PROJECT_ALPHA_ID}/sources?datasetId=${routeDataset.id}`;
    const project = makeProjectResponse({ counts: { sources: 1, datasets: 0, valid_versions: 0 } });
    const { router } = renderRoute(requestedPath, {
      ...projectRoutes([project]),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: { body: project },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/sources?limit=50`]: {
        body: { items: [routeSource], next_cursor: null, limit: 50 },
      },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [], limit: 50 } },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/datasets`]: { body: [routeDataset] },
      "GET /api/v1/system/info": { body: makeSystemInfoResponse({ import_roots: [] }) },
    });

    const main = screen.getByRole("main");
    expect(router.state.location.pathname).toBe(`/p/${PROJECT_ALPHA_ID}/sources`);
    expect(router.state.location.search).toBe(`?datasetId=${routeDataset.id}`);
    expect(await within(main).findByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(within(main).getByRole("button", { name: "Add sources" })).toBeInTheDocument();
    expect(await within(main).findByRole("row", { name: /existing\.csv/ })).toBeInTheDocument();
    expect(within(main).getByText("No recent conversion")).toBeInTheDocument();
  });

  it.each(["running", "succeeded", "failed"] as const)(
    "renders a Source and its %s conversion state inside the application route",
    async (state) => {
      const requestedPath = `/p/${PROJECT_ALPHA_ID}/sources?datasetId=${routeDataset.id}`;
      const job = routeJob(state);
      const project = makeProjectResponse({
        counts: {
          sources: 1,
          datasets: state === "succeeded" ? 1 : 0,
          valid_versions: state === "succeeded" ? 1 : 0,
        },
      });
      const { router } = renderRoute(requestedPath, {
        ...projectRoutes([project]),
        [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: { body: project },
        [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/sources?limit=50`]: {
          body: { items: [routeSource], next_cursor: null, limit: 50 },
        },
        [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [job], limit: 50 } },
        [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/datasets`]: { body: [routeDataset] },
        "GET /api/v1/system/info": { body: makeSystemInfoResponse({ import_roots: [] }) },
      });

      const main = screen.getByRole("main");
      expect(router.state.location.pathname).toBe(`/p/${PROJECT_ALPHA_ID}/sources`);
      expect(router.state.location.search).toBe(`?datasetId=${routeDataset.id}`);
      expect(await within(main).findByRole("heading", { name: "Sources" })).toBeInTheDocument();
      expect(await within(main).findByRole("row", { name: /existing\.csv/ })).toBeInTheDocument();

      if (state === "running") {
        expect(await within(main).findByText(/Current:/)).toHaveTextContent("Stage raw text");
        expect(within(main).getByRole("button", { name: "Cancel conversion" })).toBeInTheDocument();
      } else if (state === "succeeded") {
        expect(await within(main).findByRole("heading", { name: "Dataset Version created" })).toBeInTheDocument();
        expect(within(main).getByRole("link", { name: "Open Dataset Version" })).toHaveAttribute(
          "href",
          `/p/${PROJECT_ALPHA_ID}/datasets/01ARZ3NDEKTSV4RRFFQ69G5FAY/versions/01ARZ3NDEKTSV4RRFFQ69G5FAX`,
        );
      } else {
        expect(await within(main).findByRole("alert")).toHaveTextContent(
          "The operation could not be completed. Review its safe workflow status.",
        );
        expect(main.textContent).not.toContain("CONVERSION_FAILED");
      }
    },
  );
});
