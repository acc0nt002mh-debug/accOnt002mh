import type {
  HealthResponse,
  ConversionCreate,
  AnalysisPlan,
  AnalysisPlanRequest,
  DatasetCreate,
  DatasetSummary,
  DatasetVersion,
  DatasetVersionDetail,
  DatasetVersionWorkflow,
  DatasetVersionDeletionConfirm,
  DatasetVersionDeletionPreview,
  DeletionOperation,
  DeletionEventBatch,
  JobOut,
  JobPage,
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
  UploadSessionCreate,
  UploadSessionOut,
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

export function listProjects(query: ProjectListQuery = {}, signal?: AbortSignal): Promise<ProjectPage> {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null) {
      search.set(key, String(value));
    }
  }
  const suffix = search.size > 0 ? "?" + search.toString() : "";
  return apiRequest<ProjectPage>("/projects" + suffix, { signal });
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

export function getProject(pid: string, signal?: AbortSignal): Promise<ProjectOut> {
  return apiRequest<ProjectOut>("/projects/" + encodeURIComponent(pid), { signal });
}

export function patchProject(pid: string, patch: ProjectPatch): Promise<ProjectOut> {
  return apiRequest<ProjectOut>("/projects/" + encodeURIComponent(pid), {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
}

export function getProjectWorkflow(pid: string, signal?: AbortSignal): Promise<WorkflowOut> {
  return apiRequest<WorkflowOut>("/projects/" + encodeURIComponent(pid) + "/workflow", { signal });
}

export function listProjectSources(
  pid: string,
  query: SourceListQuery = {},
  signal?: AbortSignal,
): Promise<SourcePage> {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null) {
      search.set(key, String(value));
    }
  }
  const suffix = search.size > 0 ? "?" + search.toString() : "";
  return apiRequest<SourcePage>(
    "/projects/" + encodeURIComponent(pid) + "/sources" + suffix,
    { signal },
  );
}

export function getProjectSource(pid: string, sid: string): Promise<SourceOut> {
  return apiRequest<SourceOut>(
    "/projects/" + encodeURIComponent(pid) + "/sources/" + encodeURIComponent(sid),
  );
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

export function createSourceConversion(
  pid: string,
  did: string,
  sid: string,
  command: ConversionCreate,
  idempotencyKey: string,
): Promise<JobOut> {
  return apiRequest<JobOut>(
    "/projects/" + encodeURIComponent(pid) + "/datasets/" + encodeURIComponent(did) +
      "/sources/" + encodeURIComponent(sid) + "/conversions",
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

export function listProjectJobs(pid: string, signal?: AbortSignal): Promise<JobPage> {
  return apiRequest<JobPage>("/projects/" + encodeURIComponent(pid) + "/jobs", { signal });
}

export function projectJobEventsUrl(pid: string, jid: string): string {
  return API_PREFIX + "/projects/" + encodeURIComponent(pid) + "/jobs/" + encodeURIComponent(jid) + "/events";
}

export function cancelProjectJob(pid: string, jid: string): Promise<JobOut> {
  return apiRequest<JobOut>(
    "/projects/" + encodeURIComponent(pid) + "/jobs/" + encodeURIComponent(jid) + "/cancel",
    { method: "POST" },
  );
}

export function listProjectDatasets(pid: string): Promise<DatasetSummary[]> {
  return apiRequest<DatasetSummary[]>("/projects/" + encodeURIComponent(pid) + "/datasets");
}

export function createProjectDataset(pid: string, command: DatasetCreate): Promise<DatasetSummary> {
  return apiRequest<DatasetSummary>("/projects/" + encodeURIComponent(pid) + "/datasets", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(command),
  });
}

export function getProjectDataset(pid: string, did: string, signal?: AbortSignal): Promise<DatasetSummary> {
  return apiRequest<DatasetSummary>(
    "/projects/" + encodeURIComponent(pid) + "/datasets/" + encodeURIComponent(did),
    { signal },
  );
}

export function listDatasetVersions(pid: string, did: string, signal?: AbortSignal): Promise<DatasetVersion[]> {
  return apiRequest<DatasetVersion[]>(
    "/projects/" + encodeURIComponent(pid) + "/datasets/" + encodeURIComponent(did) + "/versions",
    { signal },
  );
}

export function getDatasetVersion(
  pid: string,
  did: string,
  vid: string,
  signal?: AbortSignal,
): Promise<DatasetVersionDetail> {
  return apiRequest<DatasetVersionDetail>(
    "/projects/" + encodeURIComponent(pid) + "/datasets/" + encodeURIComponent(did) + "/versions/" + encodeURIComponent(vid),
    { signal },
  );
}

export function getDatasetVersionWorkflow(
  pid: string,
  did: string,
  vid: string,
  signal?: AbortSignal,
): Promise<DatasetVersionWorkflow> {
  return apiRequest<DatasetVersionWorkflow>(
    "/projects/" + encodeURIComponent(pid) + "/datasets/" + encodeURIComponent(did) +
      "/versions/" + encodeURIComponent(vid) + "/workflow",
    { signal },
  );
}

export function previewDatasetVersionDeletion(
  pid: string,
  did: string,
  vid: string,
): Promise<DatasetVersionDeletionPreview> {
  return apiRequest<DatasetVersionDeletionPreview>(
    "/projects/" + encodeURIComponent(pid) + "/datasets/" + encodeURIComponent(did) +
      "/versions/" + encodeURIComponent(vid) + "/deletion-preview",
    { method: "POST" },
  );
}

export function confirmDatasetVersionDeletion(
  pid: string,
  operationId: string,
  command: DatasetVersionDeletionConfirm,
): Promise<DeletionOperation> {
  return apiRequest<DeletionOperation>(
    "/projects/" + encodeURIComponent(pid) + "/deletion-operations/" +
      encodeURIComponent(operationId) + "/confirm",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(command),
    },
  );
}

export function getDeletionOperation(
  pid: string,
  operationId: string,
  signal?: AbortSignal,
): Promise<DeletionOperation> {
  return apiRequest<DeletionOperation>(
    "/projects/" + encodeURIComponent(pid) + "/deletion-operations/" +
      encodeURIComponent(operationId),
    { signal },
  );
}

export function getDatasetVersionDeletionOperation(
  pid: string,
  did: string,
  vid: string,
  signal?: AbortSignal,
): Promise<DeletionOperation> {
  return apiRequest<DeletionOperation>(
    "/projects/" + encodeURIComponent(pid) + "/datasets/" + encodeURIComponent(did) +
      "/versions/" + encodeURIComponent(vid) + "/deletion-operation",
    { signal },
  );
}

export function getDeletionOperationEvents(
  pid: string,
  operationId: string,
  lastEventId = 0,
  signal?: AbortSignal,
): Promise<DeletionEventBatch> {
  const cursor = lastEventId > 0 ? "?after_event_id=" + lastEventId : "";
  return apiRequest<DeletionEventBatch>(
    "/projects/" + encodeURIComponent(pid) + "/deletion-operations/" +
      encodeURIComponent(operationId) + "/events" + cursor,
    { signal },
  );
}

export function retryDeletionCleanup(pid: string, operationId: string): Promise<DeletionOperation> {
  return apiRequest<DeletionOperation>(
    "/projects/" + encodeURIComponent(pid) + "/deletion-operations/" +
      encodeURIComponent(operationId) + "/retry",
    { method: "POST" },
  );
}

export function createProjectUploadSession(
  pid: string,
  command: UploadSessionCreate,
  idempotencyKey: string,
): Promise<UploadSessionOut> {
  return apiRequest<UploadSessionOut>(
    "/projects/" + encodeURIComponent(pid) + "/upload-sessions",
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

export function getProjectUploadSession(pid: string, uid: string, signal?: AbortSignal): Promise<UploadSessionOut> {
  return apiRequest<UploadSessionOut>(
    "/projects/" + encodeURIComponent(pid) + "/upload-sessions/" + encodeURIComponent(uid),
    { signal },
  );
}

export function putProjectUploadChunk(
  pid: string,
  uid: string,
  index: number,
  body: ArrayBuffer,
  chunkSha256: string,
  signal?: AbortSignal,
): Promise<UploadSessionOut> {
  return apiRequest<UploadSessionOut>(
    "/projects/" + encodeURIComponent(pid) + "/upload-sessions/" + encodeURIComponent(uid) +
      "/chunks/" + index,
    {
      method: "PUT",
      headers: {
        "Content-Type": "application/octet-stream",
        "X-Chunk-SHA256": chunkSha256,
      },
      body,
      signal,
    },
  );
}

export function finalizeProjectUploadSession(pid: string, uid: string): Promise<JobOut> {
  return apiRequest<JobOut>(
    "/projects/" + encodeURIComponent(pid) + "/upload-sessions/" + encodeURIComponent(uid) +
      "/finalize",
    { method: "POST" },
  );
}

export function cancelProjectUploadSession(pid: string, uid: string): Promise<UploadSessionOut> {
  return apiRequest<UploadSessionOut>(
    "/projects/" + encodeURIComponent(pid) + "/upload-sessions/" + encodeURIComponent(uid) +
      "/cancel",
    { method: "POST" },
  );
}

export function planDatasetAnalysis(
  pid: string,
  did: string,
  vid: string,
  request: AnalysisPlanRequest,
): Promise<AnalysisPlan> {
  return apiRequest<AnalysisPlan>(
    "/projects/" + encodeURIComponent(pid) + "/datasets/" + encodeURIComponent(did) +
      "/versions/" + encodeURIComponent(vid) + "/plans",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    },
  );
}
