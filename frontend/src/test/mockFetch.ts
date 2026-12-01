import { vi } from "vitest";

export interface MockResponse {
  status?: number;
  statusText?: string;
  headers?: HeadersInit;
  body: unknown;
}

export type MockRoute = MockResponse | Error;

export function createMockFetch(routes: Record<string, MockRoute>) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const rawUrl =
      typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    const url = new URL(rawUrl, "http://localhost");
    let requestMethod = init?.method;
    if (!requestMethod && typeof input !== "string" && !(input instanceof URL)) {
      requestMethod = input.method;
    }
    const key = (requestMethod ?? "GET").toUpperCase() + " " + url.pathname;
    const route = routes[key];

    if (route instanceof Error) {
      throw route;
    }
    if (!route) {
      throw new TypeError("No mock response configured for " + key);
    }

    const headers = new Headers(route.headers);
    if (!headers.has("content-type")) {
      headers.set("content-type", "application/json");
    }

    return new Response(JSON.stringify(route.body ?? null), {
      status: route.status ?? 200,
      statusText: route.statusText,
      headers,
    });
  });
}
