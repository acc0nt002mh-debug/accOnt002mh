import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/providers";
import { createAppQueryClient } from "../../app/queryClient";
import { makeProjectNotFoundProblem, makeProjectResponse, makeSystemInfoResponse, PROJECT_ALPHA_ID } from "../../test/factories";
import { createMockFetch } from "../../test/mockFetch";
import type { SourceOut } from "../../api/contracts";
import { SourcesPage } from "./SourcesPage";

const sampleSource: SourceOut = {
  id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
  project_id: PROJECT_ALPHA_ID,
  original_name: "sample.csv",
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

function sourceRoutes(overrides: Record<string, { status?: number; headers?: HeadersInit; body: unknown }> = {}) {
  return {
    [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: { body: makeProjectResponse() },
    [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/sources?limit=50`]: {
      body: { items: [sampleSource], next_cursor: null, limit: 50 },
    },
    "GET /api/v1/system/info": {
      body: makeSystemInfoResponse({
        import_roots: [{ id: "samples", label: "Sample folder" }],
      }),
    },
    ...overrides,
  };
}

function renderSources(routes: Parameters<typeof createMockFetch>[0] = sourceRoutes()) {
  const router = createMemoryRouter(
    [{ path: "/p/:pid/sources", element: <SourcesPage /> }],
    { initialEntries: [`/p/${PROJECT_ALPHA_ID}/sources`] },
  );
  const fetchMock = createMockFetch(routes);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <AppProviders client={createAppQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { router, fetchMock };
}

describe("SourcesPage", () => {
  it("shows stored metadata and only offers the next page when a cursor exists", async () => {
    renderSources();

    expect(await screen.findByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(await screen.findByRole("row", { name: /sample\.csv/ })).toBeInTheDocument();
    expect(screen.getByText("unverified")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Next page" })).not.toBeInTheDocument();
  });

  it("keeps an unknown Project on the requested Sources URL", async () => {
    const { router } = renderSources({
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: {
        status: 404,
        headers: { "content-type": "application/problem+json" },
        body: makeProjectNotFoundProblem(PROJECT_ALPHA_ID),
      },
    });

    expect(await screen.findByRole("heading", { name: "Project not found" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/p/${PROJECT_ALPHA_ID}/sources`);
    expect(screen.queryByRole("button", { name: "Upload source" })).not.toBeInTheDocument();
  });

  it("disables mutations for archived Projects while retaining their source list", async () => {
    renderSources({
      ...sourceRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: {
        body: makeProjectResponse({ status: "archived" }),
      },
    });

    expect(await screen.findByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(await screen.findByRole("row", { name: /sample\.csv/ })).toBeInTheDocument();
    expect(screen.getByLabelText("Choose a source file")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Import from a configured folder" })).toBeDisabled();
  });

  it("reuses one idempotency key when retrying the same path import", async () => {
    const { fetchMock } = renderSources({
      ...sourceRoutes(),
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/sources/import-path`]: {
        status: 503,
        headers: { "content-type": "application/problem+json" },
        body: {
          type: "urn:xadb:error:DATABASE_BUSY",
          title: "Database busy",
          status: 503,
          code: "DATABASE_BUSY",
          detail: "The database is temporarily busy.",
          instance: `/api/v1/projects/${PROJECT_ALPHA_ID}/sources/import-path`,
          request_id: "01JTESTREQUEST0000000000000",
          retryable: true,
        },
      },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Import from a configured folder" }));
    const pathInput = screen.getByRole("textbox", { name: "Relative file path" });
    await user.type(pathInput, "incoming/sample.csv");
    await user.click(screen.getByRole("button", { name: "Import source" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The database is temporarily busy.");
    await user.click(screen.getByRole("button", { name: "Import source" }));

    await waitFor(() => {
      const requests = fetchMock.mock.calls.filter(([url, init]) =>
        String(url).includes(`/projects/${PROJECT_ALPHA_ID}/sources/import-path`) &&
        (init?.method ?? "GET").toUpperCase() === "POST",
      );
      expect(requests).toHaveLength(2);
      const keys = requests.map(([, init]) => new Headers(init?.headers).get("Idempotency-Key"));
      expect(keys[0]).toBeTruthy();
      expect(keys[1]).toBe(keys[0]);
    });
    expect(screen.getByText(/Sample folder \(samples\)/)).toBeInTheDocument();
    expect(screen.queryByText(/C:\\|\/home\//)).not.toBeInTheDocument();
  });

  it("closes the import dialog on Escape and restores focus to its trigger", async () => {
    renderSources();
    const user = userEvent.setup();
    const trigger = await screen.findByRole("button", { name: "Import from a configured folder" });
    await user.click(trigger);
    const pathInput = screen.getByRole("textbox", { name: "Relative file path" });
    expect(pathInput).toHaveFocus();
    fireEvent.keyDown(pathInput, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Import from a configured folder" })).not.toBeInTheDocument();
    await waitFor(() => expect(trigger).toHaveFocus());
  });
});
