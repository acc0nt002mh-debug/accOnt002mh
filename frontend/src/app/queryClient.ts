import { QueryClient } from "@tanstack/react-query";
import { ApiHttpError, ApiNetworkError, ApiProblemError } from "../api/errors";

export function shouldRetryQuery(failureCount: number, error: unknown): boolean {
  if (failureCount >= 2) return false;
  if (error instanceof ApiNetworkError) return true;
  if (error instanceof ApiHttpError) return error.status === 429 || error.status >= 500;
  return error instanceof ApiProblemError && error.problem.retryable;
}

export function createAppQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        refetchOnWindowFocus: true,
        refetchOnReconnect: true,
        refetchIntervalInBackground: false,
        retry: shouldRetryQuery,
        retryDelay: (attempt) => Math.min(750 * 2 ** attempt, 5_000),
        staleTime: 30_000,
      },
    },
  });
}
