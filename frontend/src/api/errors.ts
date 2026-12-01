export interface ProblemFieldError {
  loc: Array<string | number>;
  code: string;
  message: string;
}

export interface ProblemDetails {
  type: string;
  title: string;
  status: number;
  code: string;
  detail: string;
  instance: string;
  request_id: string;
  retryable: boolean;
  errors?: ProblemFieldError[];
  context?: Record<string, string | number | boolean | null>;
}

export class ApiProblemError extends Error {
  readonly name = "ApiProblemError";
  readonly problem: ProblemDetails;

  constructor(problem: ProblemDetails) {
    super(problem.detail || problem.title);
    this.problem = problem;
  }

  get status(): number {
    return this.problem.status;
  }

  get code(): string {
    return this.problem.code;
  }
}

export class ApiNetworkError extends Error {
  readonly name = "ApiNetworkError";

  constructor(cause: unknown) {
    super("The backend could not be reached.", { cause });
  }
}

export class ApiHttpError extends Error {
  readonly name = "ApiHttpError";
  readonly status: number;

  constructor(status: number, statusText: string) {
    super(
      statusText
        ? "The backend returned HTTP " + status + ": " + statusText
        : "The backend returned HTTP " + status + ".",
    );
    this.status = status;
  }
}

export class ApiResponseError extends Error {
  readonly name = "ApiResponseError";

  constructor(message: string, cause?: unknown) {
    super(message, { cause });
  }
}

export function isProblemDetails(value: unknown): value is ProblemDetails {
  if (typeof value !== "object" || value === null) {
    return false;
  }

  const problem = value as Partial<ProblemDetails>;
  return (
    typeof problem.type === "string" &&
    typeof problem.title === "string" &&
    typeof problem.status === "number" &&
    typeof problem.code === "string" &&
    typeof problem.detail === "string" &&
    typeof problem.instance === "string" &&
    typeof problem.request_id === "string" &&
    typeof problem.retryable === "boolean"
  );
}

const problemMessages: Record<string, string> = {
  HOST_NOT_ALLOWED: "The backend rejected the request host.",
  ORIGIN_NOT_ALLOWED: "The backend rejected the request origin.",
  CSRF_HEADER_MISSING: "The backend rejected the request because the client header was missing.",
  INTERNAL_ERROR: "The backend encountered an internal error.",
};

export function getApiErrorMessage(error: unknown): string {
  if (error instanceof ApiProblemError) {
    return problemMessages[error.code] ?? error.message;
  }

  if (error instanceof ApiNetworkError || error instanceof ApiHttpError || error instanceof ApiResponseError) {
    return error.message;
  }

  if (error instanceof Error) {
    return error.message;
  }

  return "An unexpected error occurred.";
}

export function isBackendUnavailable(error: unknown): boolean {
  return (
    error instanceof ApiNetworkError ||
    (error instanceof ApiProblemError && error.status >= 500) ||
    (error instanceof ApiHttpError && error.status >= 500)
  );
}
