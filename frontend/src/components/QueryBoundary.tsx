import type { ReactNode } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import { getApiErrorMessage } from "../api/errors";
import { EmptyState } from "./EmptyState";
import { ErrorPanel } from "./ErrorPanel";

interface QueryBoundaryProps<T> {
  query: UseQueryResult<T, Error>;
  children: (data: T) => ReactNode;
  isEmpty?: (data: T) => boolean;
  loadingLabel?: string;
  emptyTitle?: string;
  emptyDescription?: string;
  errorTitle?: string;
  staleMessage?: string;
}

export function QueryBoundary<T>({
  query,
  children,
  isEmpty,
  loadingLabel = "Loading...",
  emptyTitle = "Nothing to show yet",
  emptyDescription,
  errorTitle = "Unable to load information",
  staleMessage,
}: QueryBoundaryProps<T>) {
  const data = query.data;

  if (data === undefined) {
    if (query.isPending) {
      return (
        <p className="query-loading" role="status" aria-live="polite">
          {loadingLabel}
        </p>
      );
    }
    if (query.isError) {
      return (
        <ErrorPanel
          title={errorTitle}
          message={getApiErrorMessage(query.error)}
          onRetry={() => void query.refetch()}
        />
      );
    }
    return null;
  }

  const content = isEmpty?.(data)
    ? <EmptyState title={emptyTitle} description={emptyDescription} />
    : children(data);

  return (
    <>
      <div className="query-sync-region">
        {query.isRefetchError ? (
          <div className="query-sync-error" role="status">
            <span>Could not sync the latest information. Showing the last saved view. {getApiErrorMessage(query.error)}</span>
            <button className="button button--secondary" type="button" onClick={() => void query.refetch()}>
              Retry sync
            </button>
          </div>
        ) : query.isFetching ? (
          <p className="query-sync-progress" role="status">Updating…</p>
        ) : staleMessage && query.isStale ? (
          <div className="query-stale" role="status">
            <span>{staleMessage}</span>
            <button className="button button--secondary" type="button" onClick={() => void query.refetch()}>
              Refresh
            </button>
          </div>
        ) : null}
      </div>
      {content}
    </>
  );
}
