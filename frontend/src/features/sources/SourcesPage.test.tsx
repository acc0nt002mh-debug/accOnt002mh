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
import { createMockFetch, type MockRoute } from "../../test/mockFetch";
import type { DatasetSummary, JobOut, SourceOut } from "../../api/contracts";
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

const sampleDataset: DatasetSummary = {
  id: "01ARZ3NDEKTSV4RRFFQ69G5FAY",
  project_id: PROJECT_ALPHA_ID,
  name: "Telemetry",
  description: null,
  created_at: "2026-12-04T00:00:00Z",
  version_count: 0,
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
    [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [], limit: 50 } },
    [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/datasets`]: { body: [sampleDataset] },
    ...overrides,
  };
}

function renderSources(
  routes: Parameters<typeof createMockFetch>[0] = sourceRoutes(),
  fetchImpl?: ReturnType<typeof createMockFetch>,
  initialPath = `/p/${PROJECT_ALPHA_ID}/sources?datasetId=${sampleDataset.id}`,
) {
  const router = createMemoryRouter(
    [{ path: "/p/:pid/sources", element: <SourcesPage /> }],
    { initialEntries: [initialPath] },
  );
  const fetchMock = fetchImpl ?? createMockFetch(routes);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <AppProviders client={createAppQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { router, fetchMock };
}

describe("SourcesPage", () => {
  it("keeps the page hierarchy visible while Sources are loading", async () => {
    const baseFetch = createMockFetch(sourceRoutes());
    let resolveSources!: (response: Response) => void;
    const pendingSources = new Promise<Response>((resolve) => {
      resolveSources = resolve;
    });
    const fetchImpl = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const rawUrl = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const url = new URL(rawUrl, "http://localhost");
      if (url.pathname.endsWith("/sources")) return pendingSources;
      return baseFetch(input, init);
    });
    renderSources(sourceRoutes(), fetchImpl);

    expect(await screen.findByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add sources" })).toBeInTheDocument();
    expect(await screen.findByRole("status")).toHaveTextContent("Loading sources...");

    await act(async () => {
      resolveSources(new Response(JSON.stringify({ items: [sampleSource], next_cursor: null, limit: 50 })));
    });
    expect(await screen.findByRole("row", { name: /sample\.csv/ })).toBeInTheDocument();
  });

  it("shows a visible Sources error without removing the page heading or intake action", async () => {
    renderSources({
      ...sourceRoutes(),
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
    });

    expect(await screen.findByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add sources" })).toBeInTheDocument();
    expect(await screen.findByRole("alert", {}, { timeout: 5_000 })).toHaveTextContent("Sources could not be loaded.");
  });

  it("opens one unified intake dialog from the single primary action", async () => {
    renderSources();

    const addButton = await screen.findByRole("button", { name: "Add sources" });
    expect(addButton).toHaveAttribute("aria-expanded", "false");
    expect(screen.getAllByRole("button", { name: "Add sources" })).toHaveLength(1);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await userEvent.setup().click(addButton);
    expect(addButton).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByRole("dialog", { name: "Add sources" })).toBeInTheDocument();
    expect(await screen.findByLabelText("Choose a source file")).toBeInTheDocument();
    expect(screen.getAllByLabelText("Choose a source file")).toHaveLength(1);
    expect(screen.getByText("Each file becomes its own Source. Select one file at a time.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import from a configured folder" })).toBeInTheDocument();
  });

  it("keeps unavailable folder import out of the intake dialog", async () => {
    renderSources({
      ...sourceRoutes(),
      "GET /api/v1/system/info": { body: makeSystemInfoResponse({ import_roots: [] }) },
    });

    await userEvent.setup().click(await screen.findByRole("button", { name: "Add sources" }));
    expect(await screen.findByRole("dialog", { name: "Add sources" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Import from a configured folder" })).not.toBeInTheDocument();
    expect(screen.queryByText(/No configured folders are available/)).not.toBeInTheDocument();
  });

  it("selects the existing upload route at the advertised direct-upload boundary", async () => {
    const defaultLimits = makeSystemInfoResponse().limits;
    renderSources({
      ...sourceRoutes(),
      "GET /api/v1/system/info": {
        body: makeSystemInfoResponse({
          limits: { ...defaultLimits, max_upload_bytes: 5, sync_import_max_bytes: 5 },
        }),
      },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Add sources" }));
    const picker = await screen.findByLabelText("Choose a source file");

    await user.upload(picker, new File(["small"], "small.csv", { type: "text/csv" }));
    expect(await screen.findByText(/small\.csv · 5 bytes · Direct upload/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload source" })).toBeInTheDocument();
    expect(screen.queryByText("Checking for a resumable upload…")).not.toBeInTheDocument();

    await user.upload(picker, new File(["larger"], "large.csv", { type: "text/csv" }));
    expect(await screen.findByText(/large\.csv · 6 bytes · Resumable upload/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload source" })).toBeInTheDocument();
    expect(screen.getByLabelText("Resumable source upload")).toBeInTheDocument();
    expect(screen.getAllByLabelText("Choose a source file")).toHaveLength(1);
  });

  it("closes the intake dialog with Escape and restores focus to Add sources", async () => {
    renderSources();
    const user = userEvent.setup();
    const addButton = await screen.findByRole("button", { name: "Add sources" });
    await user.click(addButton);
    const dialog = await screen.findByRole("dialog", { name: "Add sources" });

    fireEvent(dialog, new Event("cancel", { cancelable: true }));
    await waitFor(() => expect(addButton).toHaveFocus());
    expect(screen.queryByRole("dialog", { name: "Add sources" })).not.toBeInTheDocument();
  });

  it("shows an empty Project state without source or conversion rows", async () => {
    renderSources({
      ...sourceRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: {
        body: makeProjectResponse({ counts: { sources: 0, datasets: 0, valid_versions: 0 } }),
      },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/sources?limit=50`]: {
        body: { items: [], next_cursor: null, limit: 50 },
      },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/datasets`]: { body: [] },
    });

    expect(await screen.findByText("No sources yet")).toBeInTheDocument();
    expect(screen.getByText("Use Add sources to add an original file to this Project.")).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /sample\.csv/ })).not.toBeInTheDocument();
    expect(screen.getByText("Valid Dataset Versions").parentElement).toHaveTextContent("0");
  });

  it("keeps multiple source files as separate rows", async () => {
    const second = {
      ...sampleSource,
      id: "01ARZ3NDEKTSV4RRFFQ69G5FAX",
      original_name: `${"long-telemetry-export-".repeat(8)}.ndjson`,
      detected_format: "ndjson" as const,
    };
    renderSources({
      ...sourceRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/sources?limit=50`]: {
        body: { items: [sampleSource, second], next_cursor: null, limit: 50 },
      },
    });

    expect(await screen.findByRole("row", { name: /sample\.csv/ })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /long-telemetry-export-.*\.ndjson/ })).toBeInTheDocument();
    expect(screen.getByText("CSV")).toBeInTheDocument();
    expect(screen.getByText("NDJSON")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Create Dataset Version" })).toHaveLength(2);
  });

  it("shows Project totals, concise source metadata, and pagination state", async () => {
    renderSources();

    expect(await screen.findByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(await screen.findByRole("row", { name: /sample\.csv/ })).toBeInTheDocument();
    expect(screen.getByText("Not checked")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Source records" })).toBeInTheDocument();
    expect(screen.getByText("Datasets")).toBeInTheDocument();
    expect(screen.getByText("Valid Dataset Versions")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Next page" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Previous page" })).toHaveAttribute(
      "aria-busy",
      "false",
    );
  });

  it("requires a selected Dataset and submits conversion to that Dataset route", async () => {
    const job: JobOut = {
      id: "01ARZ3NDEKTSV4RRFFQ69G5FAZ",
      project_id: PROJECT_ALPHA_ID,
      source_id: sampleSource.id,
      dataset_id: sampleDataset.id,
      kind: "source_conversion",
      state: "queued",
      progress: { stage: "queued", completed: 0, total: 0, unit: "items" },
      result: null,
      error_code: null,
      attempt: 1,
      created_at: "2026-12-10T00:00:00Z",
      updated_at: "2026-12-10T00:00:01Z",
      started_at: null,
      finished_at: null,
      last_event_id: 1,
    };
    const conversionPath = `/api/v1/projects/${PROJECT_ALPHA_ID}/datasets/${sampleDataset.id}/sources/${sampleSource.id}/conversions`;
    const { fetchMock } = renderSources({
      ...sourceRoutes(),
      [`POST ${conversionPath}`]: { status: 202, body: job },
    }, undefined, `/p/${PROJECT_ALPHA_ID}/sources`);
    const user = userEvent.setup();

    const convert = await screen.findByRole("button", { name: "Select a Dataset" });
    expect(convert).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Create Versions in"), sampleDataset.id);
    const action = screen.getByRole("button", { name: "Create Dataset Version" });
    expect(action).toBeEnabled();
    await user.click(action);

    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(
      conversionPath,
      expect.objectContaining({ method: "POST" }),
    ));
    expect(fetchMock).not.toHaveBeenCalledWith(
      `/api/v1/projects/${PROJECT_ALPHA_ID}/sources/${sampleSource.id}/conversions`,
      expect.anything(),
    );
  });

  it("shows the safe conversion failure stage and logs only diagnostic metadata", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const failedJob: JobOut = {
      id: "01ARZ3NDEKTSV4RRFFQ69G5FAZ",
      project_id: PROJECT_ALPHA_ID,
      source_id: sampleSource.id,
      dataset_id: sampleDataset.id,
      kind: "source_conversion",
      state: "failed",
      progress: { stage: "converting", completed: 0, total: 0, unit: "items" },
      phase: "raw_text_writing",
      failure_stage: "raw_text_writing",
      error_category: "conversion",
      result: null,
      error_code: "CONVERSION_FAILED",
      attempt: 1,
      created_at: "2026-12-10T00:00:00Z",
      updated_at: "2026-12-10T00:00:01Z",
      started_at: "2026-12-10T00:00:00Z",
      finished_at: "2026-12-10T00:00:01Z",
      last_event_id: 3,
    };
    try {
      renderSources({
        ...sourceRoutes(),
        [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: {
          body: { items: [failedJob], limit: 50 },
        },
      });

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Conversion stopped during stage raw text. The original Source is preserved.",
      );
      await waitFor(() => expect(consoleError).toHaveBeenCalledWith(
        "[X-AgenticDB] Background conversion failed",
        {
          jobId: failedJob.id,
          errorCode: "CONVERSION_FAILED",
          failureStage: "raw_text_writing",
          errorCategory: "conversion",
        },
      ));
      expect(JSON.stringify(consoleError.mock.calls)).not.toContain("sample.csv");
    } finally {
      consoleError.mockRestore();
    }
  });

  it("accepts a conversion Job, persists its idempotency key for request retry, and links the Dataset Version", async () => {
    const job: JobOut = {
      id: "01ARZ3NDEKTSV4RRFFQ69G5FAZ",
      project_id: PROJECT_ALPHA_ID,
      source_id: sampleSource.id,
      dataset_id: sampleDataset.id,
      kind: "source_conversion",
      state: "succeeded",
      progress: { stage: "publishing", completed: 2, total: 2, unit: "items" },
      result: {
        dataset_id: "01ARZ3NDEKTSV4RRFFQ69G5FAY",
        dataset_version_id: "01ARZ3NDEKTSV4RRFFQ69G5FAX",
        row_count: 3,
      },
      error_code: null,
      attempt: 1,
      created_at: "2026-12-10T00:00:00Z",
      updated_at: "2026-12-10T00:00:01Z",
      started_at: "2026-12-10T00:00:00Z",
      finished_at: "2026-12-10T00:00:01Z",
      last_event_id: 3,
    };
    const routes: Record<string, MockRoute> = {
      ...sourceRoutes(),
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/datasets/${sampleDataset.id}/sources/${sampleSource.id}/conversions`]: {
        status: 202,
        body: job,
      },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [], limit: 50 } },
    };
    const baseFetch = createMockFetch(routes);
    let conversionPosts = 0;
    const idempotencyKeys: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const method = (init?.method ?? "GET").toUpperCase();
      const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url, "http://localhost");
      if (method === "POST" && url.pathname.endsWith("/conversions")) {
        conversionPosts += 1;
        idempotencyKeys.push(new Headers(init?.headers).get("Idempotency-Key") ?? "");
        if (conversionPosts === 1) throw new TypeError("simulated connection interruption");
        routes[`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`] = {
          body: { items: [job], limit: 50 },
        };
      }
      return baseFetch(input, init);
    });
    renderSources(routes, fetchMock);

    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Create Dataset Version" }));
    await user.click(await screen.findByRole("button", { name: "Retry request" }));
    expect(await screen.findByRole("link", { name: "Open Dataset Version" })).toHaveAttribute(
      "href",
      `/p/${PROJECT_ALPHA_ID}/datasets/01ARZ3NDEKTSV4RRFFQ69G5FAY/versions/01ARZ3NDEKTSV4RRFFQ69G5FAX`,
    );
    expect(conversionPosts).toBe(2);
    expect(idempotencyKeys[0]).toBeTruthy();
    expect(idempotencyKeys[1]).toBe(idempotencyKeys[0]);
    expect(screen.getByText("Completed", { selector: ".source-conversion-state__line" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Job status: Completed" })).toBeInTheDocument();
    expect(screen.queryByText(/succeeded|publishing/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /View stage details/ })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Dataset Version stages" })).not.toBeInTheDocument();
    expect(screen.queryByText("Open verified Dataset Version")).not.toBeInTheDocument();
  });

  it("shows active conversion stage and cancellation beside its Source row", async () => {
    const activeJob: JobOut = {
      id: "01ARZ3NDEKTSV4RRFFQ69G5FAZ",
      project_id: PROJECT_ALPHA_ID,
      source_id: sampleSource.id,
      dataset_id: sampleDataset.id,
      kind: "source_conversion",
      state: "running",
      progress: { stage: "converting", completed: 0, total: 0, unit: "items" },
      phase: "raw_text_writing",
      failure_stage: null,
      error_category: null,
      result: null,
      error_code: null,
      attempt: 1,
      created_at: "2026-12-10T00:00:00Z",
      updated_at: "2026-12-10T00:00:01Z",
      started_at: "2026-12-10T00:00:00Z",
      finished_at: null,
      last_event_id: 1,
    };
    renderSources({
      ...sourceRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [activeJob], limit: 50 } },
    });

    expect(await screen.findByText(/Current:/)).toHaveTextContent("Stage raw text");
    expect(screen.getByText("Running · Stage raw text")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel conversion" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /View stage details/ })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Dataset Version stages" })).not.toBeInTheDocument();
  });

  it("presents a queued Job consistently without treating its remembered phase as active", async () => {
    const queuedJob: JobOut = {
      id: "01ARZ3NDEKTSV4RRFFQ69G5FAZ",
      project_id: PROJECT_ALPHA_ID,
      source_id: sampleSource.id,
      dataset_id: sampleDataset.id,
      kind: "source_conversion",
      state: "queued",
      progress: { stage: "converting", completed: 8, total: 14, unit: "items" },
      phase: "schema_census",
      failure_stage: null,
      error_category: null,
      result: null,
      error_code: null,
      attempt: 1,
      created_at: "2026-12-10T00:00:00Z",
      updated_at: "2026-12-10T00:00:01Z",
      started_at: null,
      finished_at: null,
      last_event_id: 4,
    };
    renderSources({
      ...sourceRoutes(),
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [queuedJob], limit: 50 } },
    });

    expect(await screen.findAllByText("Waiting for a worker")).toHaveLength(2);
    expect(screen.queryByText(/Current:/)).not.toBeInTheDocument();
    const stage = screen.getByText("Infer schema", { selector: "strong" }).closest("li");
    expect(stage).toHaveClass("dataset-version-progress__step--pending");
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
    await user.click(await screen.findByRole("button", { name: "Add sources" }));
    const fileInput = await screen.findByLabelText("Choose a source file");
    await screen.findByRole("row", { name: /sample\.csv/ });
    await user.upload(fileInput, new File(["id,value\n1,2\n"], "accepted.csv"));
    await user.click(screen.getByRole("button", { name: "Upload source" }));
    const upload = ControlledUploadXhr.instances[0];
    expect(upload).toBeDefined();

    act(() => {
      upload.respond({ ...sampleSource, original_name: "accepted.csv" });
    });

    expect(await screen.findByText("accepted.csv was added to Sources. Integrity status is shown separately.")).toBeInTheDocument();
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
      [`GET /api/v1/projects/${PROJECT_BETA_ID}/datasets`]: { body: [] },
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
    await user.click(await screen.findByRole("button", { name: "Add sources" }));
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
    expect(screen.queryByRole("dialog", { name: "Add sources" })).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    // A late completion from the old request must not surface in Project B.
    act(() => {
      alphaUpload.respond({ ...sampleSource, original_name: "alpha-pending.csv" });
    });
    expect(screen.queryByText("alpha-pending.csv was added to Sources.")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Add sources" }));
    const betaInput = await screen.findByLabelText("Choose a source file");
    expect((betaInput as HTMLInputElement).files).toHaveLength(0);
    await user.upload(betaInput, new File(["id,value\n3,4\n"], "beta.csv"));
    await user.click(screen.getByRole("button", { name: "Upload source" }));
    const betaUpload = ControlledUploadXhr.instances[1];
    expect(betaUpload.url).toBe(`/api/v1/projects/${PROJECT_BETA_ID}/sources`);
    act(() => {
      betaUpload.respond({ ...betaSource, original_name: "beta.csv" });
    });
    expect(await screen.findByText("beta.csv was added to Sources. Integrity status is shown separately.")).toBeInTheDocument();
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
      expect(screen.getByText("Manage original files and create immutable Dataset Versions for this Project."))
        .toBeInTheDocument();
      expect(screen.getByText("Source integrity and Dataset Version state are tracked separately."))
        .toBeInTheDocument();
      expect(screen.getAllByText("Not checked")).toHaveLength(3);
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
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Add sources" }));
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
    await user.click(await screen.findByRole("button", { name: "Add sources" }));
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
    await user.click(await screen.findByRole("button", { name: "Add sources" }));
    const trigger = await screen.findByRole("button", { name: "Import from a configured folder" });
    await user.click(trigger);
    const pathInput = screen.getByRole("textbox", { name: "Relative file path" });
    expect(pathInput).toHaveFocus();
    fireEvent.keyDown(pathInput, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Import from a configured folder" })).not.toBeInTheDocument();
    await waitFor(() => expect(trigger).toHaveFocus());
  });
});
