import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AppProviders } from "./providers";
import { createAppQueryClient } from "./queryClient";
import { appRoutes } from "./router";
import { createMockFetch } from "../test/mockFetch";
import { makeHealthResponse, makeSystemInfoResponse } from "../test/factories";

function renderRoute(path: string) {
  const router = createMemoryRouter(appRoutes, { initialEntries: [path] });
  return render(
    <AppProviders client={createAppQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
}

describe("application routes", () => {
  it("redirects / to /system and renders mocked diagnostics", async () => {
    const fetchMock = createMockFetch({
      "GET /api/v1/health": { body: makeHealthResponse() },
      "GET /api/v1/system/info": {
        body: makeSystemInfoResponse({ app_version: "mocked-backend-version" }),
      },
    });
    vi.stubGlobal("fetch", fetchMock);
    renderRoute("/");

    expect(await screen.findByRole("heading", { name: "System status" })).toBeInTheDocument();
    expect(await screen.findByText("mocked-backend-version")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("opens /system directly", async () => {
    const fetchMock = createMockFetch({
      "GET /api/v1/health": { body: makeHealthResponse() },
      "GET /api/v1/system/info": { body: makeSystemInfoResponse() },
    });
    vi.stubGlobal("fetch", fetchMock);
    renderRoute("/system");

    expect(await screen.findByRole("heading", { name: "System status" })).toBeInTheDocument();
  });
});
