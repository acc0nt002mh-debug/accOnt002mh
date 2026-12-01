import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/providers";
import { createAppQueryClient } from "../../app/queryClient";
import { appRoutes } from "../../app/router";
import { createMockFetch } from "../../test/mockFetch";
import { makeHealthResponse, makeSystemInfoResponse } from "../../test/factories";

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
      "GET /api/v1/health": { body: makeHealthResponse({ api_version: "1.2.3" }) },
      "GET /api/v1/system/info": {
        body: makeSystemInfoResponse({
          app_version: "0.4.2",
          limits: {
            max_upload_bytes: 1_048_576,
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
    expect(fetchMock.mock.calls.map((call) => String(call[0]))).toEqual([
      "/api/v1/health",
      "/api/v1/system/info",
    ]);
  });

  it("shows offline state without inventing system information", async () => {
    const fetchMock = createMockFetch({
      "GET /api/v1/health": new TypeError("Backend is not running"),
    });
    vi.stubGlobal("fetch", fetchMock);
    renderSystemPage();

    expect(await screen.findByRole("heading", { name: "Backend unavailable" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("could not be reached");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
