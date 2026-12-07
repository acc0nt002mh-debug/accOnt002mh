import { render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/providers";
import { createAppQueryClient } from "../../app/queryClient";
import { appRoutes } from "../../app/router";
import { createMockFetch } from "../../test/mockFetch";
import { makeHealthResponse, makeProjectPage, makeSystemInfoResponse } from "../../test/factories";

const activeProjectsRoute = {
  "GET /api/v1/projects?status=active&limit=50": { body: makeProjectPage() },
};

function renderSystemPage() {
  const router = createMemoryRouter(appRoutes, { initialEntries: ["/system"] });
  return render(
    <AppProviders client={createAppQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
}

describe("SystemStatusPage", () => {
  it("renders the documented SYS-1 and SYS-2 responses", async () => {
    const fetchMock = createMockFetch({
      ...activeProjectsRoute,
      "GET /api/v1/health": { body: makeHealthResponse({ api_version: "1.2.3" }) },
      "GET /api/v1/system/info": {
        body: makeSystemInfoResponse({
          app_version: "0.4.2",
          limits: {
            max_upload_bytes: 1_048_576,
            sync_import_max_bytes: 2_097_152,
            max_rows_page: 500,
            sniff_sample_rows: 10_000,
          },
        }),
      },
    });
    vi.stubGlobal("fetch", fetchMock);
    renderSystemPage();

    expect(await screen.findByText("1.2.3")).toBeInTheDocument();
    expect(await screen.findByText("0.4.2")).toBeInTheDocument();
    expect(screen.getByText("Research imports")).toBeInTheDocument();
    expect(screen.getByText("1.0 MiB")).toBeInTheDocument();
    expect(screen.getByText("Browser Upload")).toBeInTheDocument();
    expect(screen.getByText("Local Import")).toBeInTheDocument();
    expect(screen.getByText("2.0 MiB")).toBeInTheDocument();
    expect(fetchMock.mock.calls.map((call) => String(call[0]))).toEqual(
      expect.arrayContaining([
        "/api/v1/projects?status=active&limit=50",
        "/api/v1/health",
        "/api/v1/system/info",
      ]),
    );
  });

  it("shows a health HTTP 500 as an API error instead of offline state", async () => {
    const fetchMock = createMockFetch({
      ...activeProjectsRoute,
      "GET /api/v1/health": {
        status: 500,
        statusText: "Internal Server Error",
        body: { detail: "The service failed." },
      },
    });
    vi.stubGlobal("fetch", fetchMock);
    renderSystemPage();

    expect(await screen.findByRole("heading", { name: "Health check failed" })).toBeInTheDocument();
    expect(
      within(screen.getByRole("heading", { name: "Health check failed" }).closest('[role="alert"]') as HTMLElement)
        .getByText("The backend returned HTTP 500: Internal Server Error"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Backend unavailable" })).not.toBeInTheDocument();
  });

  it("keeps health visible when system info returns HTTP 500", async () => {
    const fetchMock = createMockFetch({
      ...activeProjectsRoute,
      "GET /api/v1/health": { body: makeHealthResponse({ api_version: "1.2.3" }) },
      "GET /api/v1/system/info": {
        status: 500,
        statusText: "Internal Server Error",
        body: { detail: "The service failed." },
      },
    });
    vi.stubGlobal("fetch", fetchMock);
    renderSystemPage();

    expect(await screen.findByText("1.2.3")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "System information unavailable" })).toBeInTheDocument();
    expect(
      within(
        screen.getByRole("heading", { name: "System information unavailable" }).closest('[role="alert"]') as HTMLElement,
      ).getByText("The backend returned HTTP 500: Internal Server Error"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Backend unavailable" })).not.toBeInTheDocument();
  });

  it("shows offline state without inventing system information", async () => {
    const fetchMock = createMockFetch({
      ...activeProjectsRoute,
      "GET /api/v1/health": new TypeError("Backend is not running"),
    });
    vi.stubGlobal("fetch", fetchMock);
    renderSystemPage();

    expect(await screen.findByRole("heading", { name: "Backend unavailable" })).toBeInTheDocument();
    expect(
      within(screen.getByRole("heading", { name: "Backend unavailable" }).closest('[role="alert"]') as HTMLElement)
        .getByText(/local backend could not be reached/i),
    ).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
