import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/providers";
import { createAppQueryClient } from "../../app/queryClient";
import {
  makeProjectNotFoundProblem,
  makeProjectResponse,
  makeSystemInfoResponse,
  PROJECT_ALPHA_ID,
  PROJECT_BETA_ID,
} from "../../test/factories";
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

class ControlledUploadXhr {
  static instances: ControlledUploadXhr[] = [];
  upload: { onprogress: ((event: ProgressEvent) => void) | null } = { onprogress: null };
  status = 201;
  statusText = "Created";
  responseText = "";
  url = "";
  onload: ((event: ProgressEvent) => void) | null = null;
  onerror: ((event: ProgressEvent) => void) | null = null;
  onabort: ((event: ProgressEvent) => void) | null = null;
  aborted = false;

  constructor() {
    ControlledUploadXhr.instances.push(this);
  }

  open(_method: string, url: string) {
    this.url = url;
  }
  setRequestHeader() {}
  send() {}
  abort() {
    this.aborted = true;
    this.onabort?.(new ProgressEvent("abort"));
  }

  getResponseHeader(name: string) {
    return name.toLowerCase() === "content-type" ? "application/json" : null;
  }

  respond(body: unknown) {
    this.responseText = JSON.stringify(body);
    this.onload?.(new ProgressEvent("load"));
  }
}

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
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Previous page" })).toHaveAttribute(
      "aria-busy",
      "false",
    );
  });

  it("settles upload controls while accepted-source queries refresh in the background", async () => {
    ControlledUploadXhr.instances = [];
    vi.stubGlobal("XMLHttpRequest", ControlledUploadXhr as unknown as typeof XMLHttpRequest);

    const routes = sourceRoutes();
    const defaultFetch = createMockFetch(routes);
    let sourceReads = 0;
    let releaseRefresh!: (response: Response) => void;
    const refreshResponse = new Promise<Response>((resolve) => {
      releaseRefresh = resolve;
    });
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const rawUrl = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const url = new URL(rawUrl, "http://localhost");
      const method = (init?.method ?? (typeof input === "string" || input instanceof URL ? "GET" : input.method)).toUpperCase();
      if (method === "GET" && url.pathname.endsWith("/sources")) {
        sourceReads += 1;
        if (sourceReads > 1) return refreshResponse;
      }
      return defaultFetch(input, init);
    });
    vi.stubGlobal("fetch", fetchMock);

    const router = createMemoryRouter(
      [{ path: "/p/:pid/sources", element: <SourcesPage /> }],
      { initialEntries: [`/p/${PROJECT_ALPHA_ID}/sources`] },
    );
    render(
      <AppProviders client={createAppQueryClient()}>
        <RouterProvider router={router} />
      </AppProviders>,
    );

    const user = userEvent.setup();
    const fileInput = await screen.findByLabelText("Choose a source file");
    await screen.findByRole("row", { name: /sample\.csv/ });
    await user.upload(fileInput, new File(["id,value\n1,2\n"], "accepted.csv"));
    await user.click(screen.getByRole("button", { name: "Upload source" }));
    const upload = ControlledUploadXhr.instances[0];
    expect(upload).toBeDefined();

    act(() => {
      upload.respond({ ...sampleSource, original_name: "accepted.csv" });
    });

    expect(await screen.findByText("accepted.csv was added to Sources.")).toBeInTheDocument();
    expect(sourceReads).toBeGreaterThan(1);
    expect(fileInput).toBeEnabled();
    await user.upload(fileInput, new File(["id,value\n2,4\n"], "next.csv"));
    expect(screen.getByRole("button", { name: "Upload source" })).toBeEnabled();

    releaseRefresh(
      new Response(
        JSON.stringify({ items: [sampleSource], next_cursor: null, limit: 50 }),
        { status: 200, headers: { "content-type": "application/json" } },
      ),
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "Upload source" })).toBeEnabled());
  });

  it("cancels and resets the uploader when navigation changes Projects", async () => {
    ControlledUploadXhr.instances = [];
    vi.stubGlobal("XMLHttpRequest", ControlledUploadXhr as unknown as typeof XMLHttpRequest);

    const betaSource = { ...sampleSource, project_id: PROJECT_BETA_ID };
    const routes = {
      ...sourceRoutes(),
      [`GET /api/v1/projects/${PROJECT_BETA_ID}`]: {
        body: makeProjectResponse({ id: PROJECT_BETA_ID, name: "Beta" }),
      },
      [`GET /api/v1/projects/${PROJECT_BETA_ID}/sources?limit=50`]: {
        body: { items: [betaSource], next_cursor: null, limit: 50 },
      },
    };
    const router = createMemoryRouter(
      [{ path: "/p/:pid/sources", element: <SourcesPage /> }],
      { initialEntries: [`/p/${PROJECT_ALPHA_ID}/sources`] },
    );
    vi.stubGlobal("fetch", createMockFetch(routes));
    render(
      <AppProviders client={createAppQueryClient()}>
        <RouterProvider router={router} />
      </AppProviders>,
    );

    const user = userEvent.setup();
    const firstInput = await screen.findByLabelText("Choose a source file");
    await user.upload(firstInput, new File(["id,value\n1,2\n"], "alpha-pending.csv"));
    await user.click(screen.getByRole("button", { name: "Upload source" }));

    const alphaUpload = ControlledUploadXhr.instances[0];
    expect(alphaUpload.url).toBe(`/api/v1/projects/${PROJECT_ALPHA_ID}/sources`);
    act(() => {
      alphaUpload.upload.onprogress?.(
        { loaded: 50, total: 100, lengthComputable: true } as ProgressEvent,
      );
    });
    expect(screen.getByLabelText("Upload progress: 50%")).toBeInTheDocument();

    await act(async () => {
      await router.navigate(`/p/${PROJECT_BETA_ID}/sources`);
    });

    expect(alphaUpload.aborted).toBe(true);
    expect(await screen.findByRole("link", { name: "Beta" })).toBeInTheDocument();
    expect(screen.queryByText("alpha-pending.csv")).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Upload progress/)).not.toBeInTheDocument();
    expect(screen.queryByText(/was added to Sources/)).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    // A late completion from the old request must not surface in Project B.
    act(() => {
      alphaUpload.respond({ ...sampleSource, original_name: "alpha-pending.csv" });
    });
    expect(screen.queryByText("alpha-pending.csv was added to Sources.")).not.toBeInTheDocument();

    const betaInput = await screen.findByLabelText("Choose a source file");
    expect((betaInput as HTMLInputElement).files).toHaveLength(0);
    await user.upload(betaInput, new File(["id,value\n3,4\n"], "beta.csv"));
    await user.click(screen.getByRole("button", { name: "Upload source" }));
    const betaUpload = ControlledUploadXhr.instances[1];
    expect(betaUpload.url).toBe(`/api/v1/projects/${PROJECT_BETA_ID}/sources`);
    act(() => {
      betaUpload.respond({ ...betaSource, original_name: "beta.csv" });
    });
    expect(await screen.findByText("beta.csv was added to Sources.")).toBeInTheDocument();
  });

  it.each(["receiving", "stored", "failed"] as const)(
    "shows %s source records and summarizes visible statuses",
    async (status) => {
      const records = [
        {
          ...sampleSource,
          id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
          original_name: "receiving.csv",
          status: "receiving" as const,
          sha256: null,
          size_bytes: null,
        },
        {
          ...sampleSource,
          id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
          original_name: "stored.csv",
          status: "stored" as const,
        },
        {
          ...sampleSource,
          id: "01ARZ3NDEKTSV4RRFFQ69G5FAX",
          original_name: "failed.csv",
          status: "failed" as const,
        },
      ];
      renderSources({
        ...sourceRoutes(),
        [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: {
          body: makeProjectResponse({ counts: { sources: 1, datasets: 0, valid_versions: 0 } }),
        },
        [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/sources?limit=50`]: {
          body: { items: records, next_cursor: null, limit: 50 },
        },
      });

      expect(await screen.findByRole("row", { name: new RegExp(`${status}.csv`) })).toBeInTheDocument();
      expect(screen.getByRole("heading", { name: "Source records" })).toBeInTheDocument();
      expect(screen.getByLabelText("Source status summary")).toHaveTextContent(
        "Records on this page: 3; stored successfully: 1; receiving: 1; failed: 1.",
      );
      expect(screen.getByText("1 stored in this Project")).toBeInTheDocument();
    },
  );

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
