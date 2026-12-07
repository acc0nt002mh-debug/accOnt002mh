import type {
  HealthResponse,
  ImportPathIn,
  ProjectCreate,
  ProjectListQuery,
  ProjectOut,
  ProjectPage,
  ProjectPatch,
  SourceListQuery,
  SourceOut,
  SourcePage,
  SystemInfoResponse,
  WorkflowOut,
} from "./contracts";
import {
  ApiHttpError,
  ApiNetworkError,
  ApiProblemError,
  ApiResponseError,
  isProblemDetails,
} from "./errors";

const API_PREFIX = "/api/v1";

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  if (!path.startsWith("/") || path.startsWith("//")) {
    throw new TypeError("API paths must be relative to the versioned API root.");
  }

  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json, application/problem+json");

  if (method === "GET") {
    headers.delete("X-XADB-Client");
  } else {
    headers.set("X-XADB-Client", "web");
  }

  let response: Response;
  try {
    response = await fetch(API_PREFIX + path, {
      ...init,
      method,
      headers,
      // v0.3.1 removes session cookies and ambient credentials.
      credentials: "omit",
    });
  } catch (error) {
    throw new ApiNetworkError(error);
  }

  if (!response.ok) {
    const contentType = response.headers.get("content-type")?.toLowerCase() ?? "";
    if (contentType.includes("application/problem+json")) {
      try {
        const problem: unknown = await response.json();
        if (isProblemDetails(problem)) {
          throw new ApiProblemError(problem);
        }
      } catch (error) {
        if (error instanceof ApiProblemError) {
          throw error;
        }
      }
    }

    throw new ApiHttpError(response.status, response.statusText);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  try {
    return (await response.json()) as T;
  } catch (error) {
    throw new ApiResponseError("The backend returned an invalid JSON response.", error);
  }
}

export function getHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/health");
}

export function getSystemInfo(): Promise<SystemInfoResponse> {
  return apiRequest<SystemInfoResponse>("/system/info");
}

export function listProjects(query: ProjectListQuery = {}): Promise<ProjectPage> {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null) {
      search.set(key, String(value));
    }
  }
  const suffix = search.size > 0 ? "?" + search.toString() : "";
  return apiRequest<ProjectPage>("/projects" + suffix);
}

export function createProject(
  command: ProjectCreate,
  idempotencyKey: string,
): Promise<ProjectOut> {
  return apiRequest<ProjectOut>("/projects", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(command),
  });
}

export function getProject(pid: string): Promise<ProjectOut> {
  return apiRequest<ProjectOut>("/projects/" + encodeURIComponent(pid));
}

export function patchProject(pid: string, patch: ProjectPatch): Promise<ProjectOut> {
  return apiRequest<ProjectOut>("/projects/" + encodeURIComponent(pid), {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
}

export function getProjectWorkflow(pid: string): Promise<WorkflowOut> {
  return apiRequest<WorkflowOut>("/projects/" + encodeURIComponent(pid) + "/workflow");
}

export function listProjectSources(pid: string, query: SourceListQuery = {}): Promise<SourcePage> {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null) {
      search.set(key, String(value));
    }
  }
  const suffix = search.size > 0 ? "?" + search.toString() : "";
  return apiRequest<SourcePage>(
    "/projects/" + encodeURIComponent(pid) + "/sources" + suffix,
  );
}

export function getSource(sid: string): Promise<SourceOut> {
  return apiRequest<SourceOut>("/sources/" + encodeURIComponent(sid));
}

export function importProjectSourcePath(
  pid: string,
  command: ImportPathIn,
  idempotencyKey: string,
): Promise<SourceOut> {
  return apiRequest<SourceOut>(
    "/projects/" + encodeURIComponent(pid) + "/sources/import-path",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify(command),
    },
  );
}
