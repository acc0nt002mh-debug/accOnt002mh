import type { SourceOut } from "../../api/contracts";
import {
  ApiHttpError,
  ApiNetworkError,
  ApiProblemError,
  ApiResponseError,
  isProblemDetails,
} from "../../api/errors";

export interface UploadProgress {
  loaded: number;
  total: number | null;
}

export interface UploadOptions {
  signal: AbortSignal;
  onProgress: (progress: UploadProgress) => void;
}

export function uploadSourceWithProgress(
  pid: string,
  file: File,
  { signal, onProgress }: UploadOptions,
): Promise<SourceOut> {
  if (signal.aborted) {
    return Promise.reject(new DOMException("Upload cancelled.", "AbortError"));
  }

  return new Promise<SourceOut>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const form = new FormData();
    form.append("file", file, file.name);

    const cleanup = () => signal.removeEventListener("abort", abort);
    const abort = () => xhr.abort();

    xhr.open("POST", "/api/v1/projects/" + encodeURIComponent(pid) + "/sources");
    xhr.withCredentials = false;
    xhr.setRequestHeader("Accept", "application/json, application/problem+json");
    xhr.setRequestHeader("X-XADB-Client", "web");

    xhr.upload.onprogress = (event) => {
      onProgress({
        loaded: event.loaded,
        total: event.lengthComputable ? event.total : null,
      });
    };

    xhr.onload = () => {
      cleanup();
      if (xhr.status < 200 || xhr.status >= 300) {
        const contentType = xhr.getResponseHeader("content-type")?.toLowerCase() ?? "";
        if (contentType.includes("application/problem+json")) {
          try {
            const problem: unknown = JSON.parse(xhr.responseText);
            if (isProblemDetails(problem)) {
              reject(new ApiProblemError(problem));
              return;
            }
          } catch {
            // Use the HTTP status when an error body is malformed.
          }
        }
        reject(new ApiHttpError(xhr.status, xhr.statusText));
        return;
      }

      try {
        const value: unknown = JSON.parse(xhr.responseText);
        if (typeof value !== "object" || value === null || !("id" in value)) {
          throw new TypeError("Missing source identity.");
        }
        resolve(value as SourceOut);
      } catch (error) {
        reject(new ApiResponseError("The backend returned an invalid source response.", error));
      }
    };

    xhr.onerror = () => {
      cleanup();
      reject(new ApiNetworkError(new TypeError("The source upload request failed.")));
    };

    xhr.onabort = () => {
      cleanup();
      reject(new DOMException("Upload cancelled.", "AbortError"));
    };

    signal.addEventListener("abort", abort, { once: true });
    xhr.send(form);
  });
}
