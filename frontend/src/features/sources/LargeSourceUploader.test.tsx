import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createHash } from "node:crypto";
import { describe, expect, it, vi } from "vitest";
import { afterEach } from "vitest";
import { AppProviders } from "../../app/providers";
import { createAppQueryClient } from "../../app/queryClient";
import { PROJECT_ALPHA_ID } from "../../test/factories";
import { createMockFetch, type MockRoute } from "../../test/mockFetch";
import { LargeSourceUploader } from "./LargeSourceUploader";

const SESSION_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
const JOB_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAZ";

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  readonly url: string;
  private listeners = new Map<string, Array<(event: MessageEvent<string>) => void>>();
  closed = false;

  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: EventListenerOrEventListenerObject) {
    const handlers = this.listeners.get(type) ?? [];
    handlers.push((event) => typeof listener === "function" ? listener(event) : listener.handleEvent(event));
    this.listeners.set(type, handlers);
  }

  close() {
    this.closed = true;
  }

  emit(type: string, value: unknown) {
    const event = new MessageEvent<string>(type, { data: JSON.stringify(value) });
    for (const listener of this.listeners.get(type) ?? []) listener(event);
  }
}

afterEach(() => {
  FakeEventSource.instances = [];
});

function digest(value: string): string {
  return createHash("sha256").update(value).digest("hex");
}

function configureCrypto() {
  let keyNumber = 0;
  vi.stubGlobal("crypto", {
    randomUUID: () => `upload-key-${++keyNumber}`,
    getRandomValues: (value: Uint8Array) => value.fill(7),
    subtle: {
      digest: async (_algorithm: string, data: ArrayBuffer) =>
        createHash("sha256").update(Buffer.from(data)).digest(),
    },
  } as unknown as Crypto);
}

function uploadSession(
  originalName: string,
  size: number,
  chunkSize: number,
  receivedChunks: Array<{ index: number; size_bytes: number; sha256: string }> = [],
) {
  return {
    id: SESSION_ID,
    project_id: PROJECT_ALPHA_ID,
    source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
    job_id: null,
    original_name: originalName,
    expected_size_bytes: size,
    expected_sha256: null,
    chunk_size_bytes: chunkSize,
    chunk_count: Math.ceil(size / chunkSize),
    received_bytes: receivedChunks.reduce((sum, chunk) => sum + chunk.size_bytes, 0),
    received_chunks: receivedChunks,
    state: "active",
    expires_at: "2026-12-11T00:00:00Z",
    created_at: "2026-12-10T00:00:00Z",
    updated_at: "2026-12-10T00:00:00Z",
  };
}

function queuedJob() {
  return {
    id: JOB_ID,
    project_id: PROJECT_ALPHA_ID,
    source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
    kind: "source_upload",
    state: "succeeded",
    progress: { stage: "publishing", completed: 1, total: 1, unit: "items" },
    result: { source_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW", size_bytes: 16, sha256: "a".repeat(64) },
    error_code: null,
    attempt: 1,
    created_at: "2026-12-10T00:00:00Z",
    updated_at: "2026-12-10T00:00:01Z",
    started_at: "2026-12-10T00:00:00Z",
    finished_at: "2026-12-10T00:00:01Z",
    last_event_id: 3,
  };
}

function renderUploader(routes: Record<string, MockRoute>, fetcher?: ReturnType<typeof createMockFetch>) {
  const fetchMock = fetcher ?? createMockFetch(routes);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <AppProviders client={createAppQueryClient()}>
      <LargeSourceUploader pid={PROJECT_ALPHA_ID} />
    </AppProviders>,
  );
  return fetchMock;
}

describe("LargeSourceUploader", () => {
  it("retries session creation with the same key, uploads bounded chunks, and publishes a background Job", async () => {
    configureCrypto();
    window.localStorage.clear();
    const data = "id,value\n001,ok\n";
    const session = uploadSession("large.csv", data.length, 16 * 1024 * 1024);
    const routes: Record<string, MockRoute> = {
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [], limit: 50 } },
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions`]: { status: 201, body: session },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}`]: { body: session },
      [`PUT /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}/chunks/0`]: {
        status: 200,
        body: { ...session, received_bytes: data.length, received_chunks: [{ index: 0, size_bytes: data.length, sha256: digest(data) }] },
      },
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}/finalize`]: {
        status: 202,
        body: queuedJob(),
      },
    };
    const baseFetch = createMockFetch(routes);
    let sessionPosts = 0;
    const idempotencyKeys: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "POST" && raw.endsWith("/upload-sessions")) {
        sessionPosts += 1;
        idempotencyKeys.push(new Headers(init?.headers).get("Idempotency-Key") ?? "");
        if (sessionPosts === 1) throw new TypeError("simulated connection interruption");
      }
      if (method === "POST" && raw.endsWith("/finalize")) {
        routes[`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`] = {
          body: { items: [queuedJob()], limit: 50 },
        };
      }
      return baseFetch(input, init);
    });
    renderUploader(routes, fetchMock);

    const user = userEvent.setup();
    const file = new File([data], "large.csv", { type: "text/csv" });
    await user.upload(screen.getByLabelText("Choose a file for resumable upload"), file);
    await user.click(screen.getByRole("button", { name: "Start resumable upload" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("backend could not be reached");
    await user.click(screen.getByRole("button", { name: "Start resumable upload" }));
    expect(await screen.findByText(/Source ready\./)).toBeInTheDocument();
    expect(screen.queryByText(/Source is stored and verified/)).not.toBeInTheDocument();

    expect(idempotencyKeys).toHaveLength(2);
    expect(idempotencyKeys[0]).toBeTruthy();
    expect(idempotencyKeys[1]).toBe(idempotencyKeys[0]);
    const chunkCall = fetchMock.mock.calls.find(([input, init]) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      return raw.endsWith("/chunks/0") && init?.method === "PUT";
    });
    expect(chunkCall).toBeDefined();
    expect(new Headers(chunkCall?.[1]?.headers).get("X-Chunk-SHA256")).toBe(digest(data));
    expect(chunkCall?.[1]?.body).toBeInstanceOf(ArrayBuffer);
    expect(window.localStorage.getItem(`xadb:resumable-upload:${PROJECT_ALPHA_ID}`)).toBeNull();
  });

  it("reports verified chunks separately from Source storage while assembly is pending", async () => {
    configureCrypto();
    window.localStorage.clear();
    const data = "id,value\n001,ok\n";
    const session = uploadSession("pending.csv", data.length, 16 * 1024 * 1024);
    const pendingJob = { ...queuedJob(), state: "queued", result: null, started_at: null, finished_at: null };
    const routes: Record<string, MockRoute> = {
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [], limit: 50 } },
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions`]: { status: 201, body: session },
      [`PUT /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}/chunks/0`]: {
        status: 200,
        body: { ...session, received_bytes: data.length, received_chunks: [{ index: 0, size_bytes: data.length, sha256: digest(data) }] },
      },
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}/finalize`]: {
        status: 202,
        body: pendingJob,
      },
    };
    const baseFetch = createMockFetch(routes);
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (raw.endsWith("/finalize")) {
        routes[`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`] = {
          body: { items: [pendingJob], limit: 50 },
        };
      }
      return baseFetch(input, init);
    });
    renderUploader(routes, fetchMock);

    const user = userEvent.setup();
    await user.upload(screen.getByLabelText("Choose a file for resumable upload"), new File([data], "pending.csv"));
    await user.click(screen.getByRole("button", { name: "Start resumable upload" }));

    expect(await screen.findByText("File transfer completed. Your Source is now being finalized.")).toBeInTheDocument();
    expect(screen.getByText(/1 of 1 chunk accepted/)).toBeInTheDocument();
    expect(screen.getByText(/Source finalization · queued/)).toBeInTheDocument();
    expect(screen.queryByText(/Upload complete\. The Source is stored/)).not.toBeInTheDocument();
    expect(screen.queryByText(/integrity status is verified/i)).not.toBeInTheDocument();
  });

  it("renders assembly progress from Job SSE and reaches Source ready without starting conversion", async () => {
    configureCrypto();
    vi.stubGlobal("EventSource", FakeEventSource);
    window.localStorage.clear();
    const data = "id,value\n001,ok\n";
    const session = uploadSession("live.csv", data.length, 16 * 1024 * 1024);
    const pendingJob = { ...queuedJob(), state: "queued", result: null, started_at: null, finished_at: null };
    const routes: Record<string, MockRoute> = {
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [], limit: 50 } },
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions`]: { status: 201, body: session },
      [`PUT /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}/chunks/0`]: {
        status: 200,
        body: { ...session, received_bytes: data.length, received_chunks: [{ index: 0, size_bytes: data.length, sha256: digest(data) }] },
      },
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}/finalize`]: { status: 202, body: pendingJob },
    };
    const baseFetch = createMockFetch(routes);
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (raw.endsWith("/finalize")) {
        routes[`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`] = { body: { items: [pendingJob], limit: 50 } };
      }
      return baseFetch(input, init);
    });
    const user = userEvent.setup();
    renderUploader(routes, fetchMock);
    await user.upload(screen.getByLabelText("Choose a file for resumable upload"), new File([data], "live.csv"));
    await user.click(screen.getByRole("button", { name: "Start resumable upload" }));

    await screen.findByText("File transfer completed. Your Source is now being finalized.");
    await waitFor(() => expect(FakeEventSource.instances).toHaveLength(1));
    expect(FakeEventSource.instances[0].url).toBe(`/api/v1/projects/${PROJECT_ALPHA_ID}/jobs/${JOB_ID}/events`);
    act(() => FakeEventSource.instances[0].emit("job.progress", {
      event_type: "job.progress",
      payload: { state: "running", stage: "validating", completed: 16, total: 100, unit: "bytes" },
    }));
    expect(await screen.findByText(/Source finalization · running · validating · 16 of 100 bytes/)).toBeInTheDocument();

    act(() => FakeEventSource.instances[0].emit("job.succeeded", {
      event_type: "job.succeeded",
      payload: { state: "succeeded" },
    }));
    expect(await screen.findByText(/Source ready\./)).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([request]) => String(request).includes("/conversions"))).toBe(false);
    expect(fetchMock.mock.calls.filter(([request, init]) => String(request).includes("/upload-sessions") && init?.method === "POST")).toHaveLength(2);
  });

  it("validates accepted chunk hashes before resuming a reselected file", async () => {
    configureCrypto();
    const matching = "abcdefgh";
    const acceptedChunk = { index: 0, size_bytes: 4, sha256: digest("abcd") };
    const session = uploadSession("resume.csv", matching.length, 4, [acceptedChunk]);
    window.localStorage.setItem(`xadb:resumable-upload:${PROJECT_ALPHA_ID}`, JSON.stringify({
      idempotencyKey: "existing-operation-key",
      sessionId: SESSION_ID,
      originalName: "resume.csv",
      expectedSizeBytes: matching.length,
      jobId: null,
    }));
    const routes: Record<string, MockRoute> = {
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [], limit: 50 } },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}`]: { body: session },
      [`PUT /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}/chunks/1`]: {
        status: 200,
        body: {
          ...session,
          received_bytes: matching.length,
          received_chunks: [acceptedChunk, { index: 1, size_bytes: 4, sha256: digest("efgh") }],
        },
      },
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}/finalize`]: {
        status: 202,
        body: queuedJob(),
      },
    };
    const baseFetch = createMockFetch(routes);
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (raw.endsWith("/finalize")) {
        routes[`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`] = {
          body: { items: [queuedJob()], limit: 50 },
        };
      }
      return baseFetch(input, init);
    });
    renderUploader(routes, fetchMock);
    const user = userEvent.setup();
    await screen.findByText(/1 of 2 chunks accepted/);
    const input = screen.getByLabelText("Choose a file for resumable upload");
    await user.upload(input, new File(["xxxxefgh"], "resume.csv"));
    await user.click(screen.getByRole("button", { name: "Resume upload" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("does not match the already accepted");
    expect(fetchMock.mock.calls.some(([request]) => String(request).endsWith("/chunks/1"))).toBe(false);

    await user.upload(input, new File([matching], "resume.csv"));
    await user.click(screen.getByRole("button", { name: "Resume upload" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([request, init]) => {
      const raw = typeof request === "string" ? request : request instanceof URL ? request.toString() : request.url;
      return raw.endsWith("/chunks/1") && init?.method === "PUT";
    })).toBe(true));
  });

  it("aborts the current chunk and cancels the persistent session", async () => {
    configureCrypto();
    window.localStorage.clear();
    const data = "cancel-me";
    const session = uploadSession("cancel.csv", data.length, 16 * 1024 * 1024);
    const cancelled = { ...session, state: "cancelled" as const };
    const routes: Record<string, MockRoute> = {
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/jobs`]: { body: { items: [], limit: 50 } },
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions`]: { status: 201, body: session },
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/upload-sessions/${SESSION_ID}/cancel`]: { body: cancelled },
    };
    const baseFetch = createMockFetch(routes);
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (raw.endsWith("/chunks/0")) {
        return await new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true });
        });
      }
      return baseFetch(input, init);
    });
    renderUploader(routes, fetchMock);
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText("Choose a file for resumable upload"), new File([data], "cancel.csv"));
    await user.click(screen.getByRole("button", { name: "Start resumable upload" }));
    const cancelButton = await screen.findByRole("button", { name: "Cancel upload" });
    await user.click(cancelButton);

    expect(await screen.findByText("Upload cancelled. No incomplete Source was published.")).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([request, init]) => {
      const raw = typeof request === "string" ? request : request instanceof URL ? request.toString() : request.url;
      return raw.endsWith("/cancel") && init?.method === "POST";
    })).toBe(true);
    expect(window.localStorage.getItem(`xadb:resumable-upload:${PROJECT_ALPHA_ID}`)).toBeNull();
  });
});
