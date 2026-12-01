import { describe, expect, it, vi } from "vitest";
import { apiRequest, getHealth } from "./client";
import { ApiNetworkError } from "./errors";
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

  it("sends the required header on writes and omits credentials", async () => {
    const fetchMock = createMockFetch({
      "GET /api/v1/health": { body: { status: "ok", api_version: "1.0" } },
      "POST /api/v1/projects": { body: { id: "project" } },
    });
    vi.stubGlobal("fetch", fetchMock);

    await getHealth();
    await apiRequest("/projects", {
      method: "POST",
      credentials: "include",
      body: JSON.stringify({ name: "Example" }),
    });

    const getOptions = fetchMock.mock.calls[0]?.[1];
    const postOptions = fetchMock.mock.calls[1]?.[1];
    expect(new Headers(getOptions?.headers).has("X-XADB-Client")).toBe(false);
    expect(new Headers(postOptions?.headers).get("X-XADB-Client")).toBe("web");
    expect(postOptions?.credentials).toBe("omit");
  });

  it("turns a rejected fetch into a typed network failure", async () => {
    const fetchMock = createMockFetch({
      "GET /api/v1/health": new TypeError("Failed to fetch"),
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(getHealth()).rejects.toBeInstanceOf(ApiNetworkError);
  });
});
