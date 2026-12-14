import { describe, expect, it, vi } from "vitest";
import {
  apiRequest,
  createProject,
  getHealth,
  getProject,
  getProjectSource,
  getProjectWorkflow,
  listProjects,
  patchProject,
} from "./client";
import { ApiHttpError, ApiNetworkError, ApiProblemError, isBackendUnavailable } from "./errors";
import { createMockFetch } from "../test/mockFetch";

describe("apiRequest", () => {
  it("parses Problem+JSON error responses", async () => {
    const problem = {
      type: "urn:xadb:error:VALIDATION_ERROR",
      title: "Validation failed",
      status: 422,
      code: "VALIDATION_ERROR",
      detail: "A field is invalid.",
      instance: "/api/v1/projects",
      request_id: "01JTESTREQUEST0000000000000",
      retryable: false,
      errors: [{ loc: ["body", "name"], code: "REQUIRED", message: "Required." }],
    };
    const fetchMock = createMockFetch({
      "POST /api/v1/projects": {
        status: 422,
        headers: { "content-type": "application/problem+json" },
        body: problem,
      },
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      apiRequest("/projects", {
        method: "POST",
        body: JSON.stringify({ name: "" }),
      }),
    ).rejects.toMatchObject({
      name: "ApiProblemError",
      code: "VALIDATION_ERROR",
      status: 422,
      problem: { request_id: "01JTESTREQUEST0000000000000" },
    });
  });

  it("sends X-XADB-Client on non-GET requests", async () => {
    const fetchMock = createMockFetch({
      "GET /api/v1/health": { body: { status: "ok", api_version: "1.0" } },
      "POST /api/v1/projects": { body: { id: "project" } },
      "PATCH /api/v1/projects/project": { body: { id: "project" } },
    });
    vi.stubGlobal("fetch", fetchMock);

    await getHealth();
    await apiRequest("/projects", { method: "POST", body: "{}" });
    await apiRequest("/projects/project", { method: "PATCH", body: "{}" });

    const options = fetchMock.mock.calls.map((call) => call[1]);
    expect(new Headers(options[0]?.headers).has("X-XADB-Client")).toBe(false);
    expect(new Headers(options[1]?.headers).get("X-XADB-Client")).toBe("web");
    expect(new Headers(options[2]?.headers).get("X-XADB-Client")).toBe("web");
  });

  it("omits caller-supplied ambient credentials on state-changing requests", async () => {
    const fetchMock = createMockFetch({
      "POST /api/v1/projects": { body: { id: "project" } },
    });
    vi.stubGlobal("fetch", fetchMock);

    await apiRequest("/projects", {
      method: "POST",
      credentials: "include",
      body: JSON.stringify({ name: "Example" }),
    });

    const fetchOptions = fetchMock.mock.calls[0]?.[1];
    expect(fetchOptions?.credentials).toBe("omit");
  });

  it("classifies a rejected fetch as a network failure", async () => {
    const fetchMock = createMockFetch({
      "GET /api/v1/health": new TypeError("Failed to fetch"),
    });
    vi.stubGlobal("fetch", fetchMock);

    const error = await getHealth().then(() => undefined, (caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiNetworkError);
    expect(isBackendUnavailable(error)).toBe(true);
  });

  it("keeps an HTTP 500 response as an API error, not a network failure", async () => {
    const fetchMock = createMockFetch({
      "GET /api/v1/health": {
        status: 500,
        statusText: "Internal Server Error",
        body: { detail: "The service failed." },
      },
    });
    vi.stubGlobal("fetch", fetchMock);

    const error = await getHealth().then(() => undefined, (caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiHttpError);
    expect(isBackendUnavailable(error)).toBe(false);
  });

  it("does not classify a Problem+JSON 500 as a network failure", async () => {
    const fetchMock = createMockFetch({
      "GET /api/v1/health": {
        status: 500,
        headers: { "content-type": "application/problem+json" },
        body: {
          type: "urn:xadb:error:INTERNAL_ERROR",
          title: "Internal server error",
          status: 500,
          code: "INTERNAL_ERROR",
          detail: "The backend encountered an internal error.",
          instance: "/api/v1/health",
          request_id: "01JTESTREQUEST0000000000000",
          retryable: true,
        },
      },
    });
    vi.stubGlobal("fetch", fetchMock);

    const error = await getHealth().then(() => undefined, (caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiProblemError);
    expect(isBackendUnavailable(error)).toBe(false);
  });

  it("sends typed Project requests with the documented headers and query values", async () => {
    const project = { id: "01JTESTPROJECT00000000000000", name: "Example" };
    const fetchMock = createMockFetch({
      "GET /api/v1/projects": { body: { items: [], next_cursor: null, limit: 50 } },
      "GET /api/v1/projects/01JTESTPROJECT00000000000000": { body: project },
      "POST /api/v1/projects": { status: 201, body: project },
      "PATCH /api/v1/projects/01JTESTPROJECT00000000000000": { body: project },
    });
    vi.stubGlobal("fetch", fetchMock);

    await listProjects({ status: "archived", limit: 50, cursor: "next cursor" });
    await getProject(project.id);
    await createProject({ name: "Example" }, "operation-key-1");
    await patchProject(project.id, { status: "archived" });

    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "/api/v1/projects?status=archived&limit=50&cursor=next+cursor",
    );
    expect(new Headers(fetchMock.mock.calls[2]?.[1]?.headers).get("Idempotency-Key")).toBe(
      "operation-key-1",
    );
    expect(new Headers(fetchMock.mock.calls[2]?.[1]?.headers).get("Content-Type")).toBe(
      "application/json",
    );
    expect(new Headers(fetchMock.mock.calls[2]?.[1]?.headers).get("X-XADB-Client")).toBe("web");
    expect(new Headers(fetchMock.mock.calls[3]?.[1]?.headers).get("X-XADB-Client")).toBe("web");
    expect(fetchMock.mock.calls[3]?.[0]).toBe(
      "/api/v1/projects/01JTESTPROJECT00000000000000",
    );
  });

  it("requests the workflow under the immutable Project ID", async () => {
    const fetchMock = createMockFetch({
      "GET /api/v1/projects/01JTESTPROJECT00000000000000/workflow": {
        body: { stages: [], next_stage: null },
      },
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(getProjectWorkflow("01JTESTPROJECT00000000000000")).resolves.toEqual({
      stages: [],
      next_stage: null,
    });
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "/api/v1/projects/01JTESTPROJECT00000000000000/workflow",
    );
  });

  it("requests Source detail under its owning Project", async () => {
    const projectId = "01ARZ3NDEKTSV4RRFFQ69G5FAW";
    const sourceId = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
    const source = { id: sourceId, project_id: projectId };
    const fetchMock = createMockFetch({
      [`GET /api/v1/projects/${projectId}/sources/${sourceId}`]: { body: source },
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(getProjectSource(projectId, sourceId)).resolves.toEqual(source);
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      `/api/v1/projects/${projectId}/sources/${sourceId}`,
    );
  });
});
