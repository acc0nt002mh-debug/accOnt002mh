import type { UseQueryResult } from "@tanstack/react-query";
import { ApiProblemError, getApiErrorMessage } from "../../api/errors";
import type { ProjectPage } from "../../api/contracts";
import { ErrorPanel } from "../../components/ErrorPanel";
import { QueryBoundary } from "../../components/QueryBoundary";
import { ArchivedSessionRow } from "./ArchivedSessionRow";

interface ArchivedSessionsPanelProps {
  cursor?: string;
  onNextPage: (cursor: string) => void;
  onFirstPage: () => void;
  query: UseQueryResult<ProjectPage, Error>;
}

export function ArchivedSessionsPanel({
  cursor,
  onNextPage,
  onFirstPage,
  query,
}: ArchivedSessionsPanelProps) {
  if (!cursor && query.isSuccess && query.data.items.length === 0) return null;

  const invalidCursor = query.error instanceof ApiProblemError && query.error.code === "CURSOR_INVALID";

  return (
    <section aria-labelledby="archived-sessions-title" className="home-section">
      <h2 id="archived-sessions-title">Archived sessions</h2>
      {invalidCursor ? (
        <ErrorPanel
          title="Archived sessions page expired"
          message={getApiErrorMessage(query.error)}
          onRetry={onFirstPage}
          retryLabel="Show archived sessions"
        />
      ) : (
        <QueryBoundary
          query={query}
          loadingLabel="Loading archived sessions..."
          emptyTitle="No archived sessions on this page"
          errorTitle="Archived sessions unavailable"
          isEmpty={(page) => page.items.length === 0}
        >
          {(page) => {
            const nextCursor = page.next_cursor;
            return (
              <>
                <ul className="session-list">
                  {page.items.map((project) => (
                    <ArchivedSessionRow key={project.id} project={project} />
                  ))}
                </ul>
                {nextCursor ? (
                  <button
                    className="button button--secondary"
                    onClick={() => onNextPage(nextCursor)}
                    type="button"
                  >
                    Load more archived sessions
                  </button>
                ) : null}
              </>
            );
          }}
        </QueryBoundary>
      )}
    </section>
  );
}
