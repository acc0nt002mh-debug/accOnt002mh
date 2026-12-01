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
}

export function QueryBoundary<T>({
  query,
  children,
  isEmpty,
  loadingLabel = "Loading...",
  emptyTitle = "Nothing to show yet",
  emptyDescription,
  errorTitle = "Unable to load information",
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

  if (isEmpty?.(data)) {
    return <EmptyState title={emptyTitle} description={emptyDescription} />;
  }

  const content = children(data);
  if (query.isStale || query.isRefetchError) {
    return (
      <>
        <div className="query-stale" role="status">
          <span>Showing saved information that may be out of date.</span>
          <button className="button" type="button" onClick={() => void query.refetch()}>
            Refresh
          </button>
        </div>
        {content}
      </>
    );
  }

  return content;
}
