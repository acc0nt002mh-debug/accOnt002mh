import { useState } from "react";
import { Link, useParams } from "react-router";
import { ApiProblemError, getApiErrorMessage } from "../../api/errors";
import { useSystemInfo } from "../../api/useSystemInfo";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { QueryBoundary } from "../../components/QueryBoundary";
import { useProject } from "../projects/hooks";
import { ArchivedBanner } from "../projects/ArchivedBanner";
import { useProjectSources } from "./hooks";
import { ImportPathDialog } from "./ImportPathDialog";
import { SourceTable } from "./SourceTable";
import { SourceUploader } from "./SourceUploader";

export function SourcesPage() {
  const pid = useParams().pid;
  const project = useProject(pid);
  const [pageState, setPageState] = useState<{ pid: string | undefined; cursors: string[] }>({
    pid,
    cursors: [],
  });
  const cursorStack = pageState.pid === pid ? pageState.cursors : [];
  const cursor = cursorStack[cursorStack.length - 1];
  const sources = useProjectSources(pid, cursor, project.isSuccess);
  const systemInfo = useSystemInfo(project.isSuccess);

  if (!pid) {
    return <EmptyState title="Project not found" description="The Project ID is missing from this route." />;
  }

  if (project.isPending) {
    return <p className="query-loading" role="status">Loading Project...</p>;
  }

  if (project.isError) {
    if (project.error instanceof ApiProblemError && project.error.code === "PROJECT_NOT_FOUND") {
      return (
        <section className="sources-page" aria-label="Project not found">
          <EmptyState
            title="Project not found"
            description="This Project does not exist or is no longer available. The current URL has been preserved."
          />
          <Link className="button button--secondary" to="/">Go to Home</Link>
        </section>
      );
    }
    return (
      <ErrorPanel
        title="Project unavailable"
        message={getApiErrorMessage(project.error)}
        onRetry={() => void project.refetch()}
      />
    );
  }

  const archived = project.data.status === "archived";
  const roots = systemInfo.data?.import_roots ?? [];
  const pageItems = sources.data?.items ?? [];
  const statusCounts = pageItems.reduce(
    (counts, source) => {
      counts[source.status] += 1;
      return counts;
    },
    { receiving: 0, stored: 0, failed: 0 },
  );

  return (
    <div className="sources-page">
      <header className="page-heading sources-page__heading">
        <div>
          <Link className="sources-page__back" to={`/p/${encodeURIComponent(pid)}`}>
            {project.data.name}
          </Link>
          <h1>Sources</h1>
          <p>Original files stored for this Project.</p>
        </div>
      </header>
      {archived ? <ArchivedBanner pid={pid} /> : null}
      <section aria-label="Add a source" className="source-intake-panel">
        <SourceUploader key={pid} pid={pid} disabled={archived} />
        <div className="source-import-entry">
          <h2>Import from a configured folder</h2>
          {systemInfo.isPending ? (
            <p className="query-loading" role="status">Loading configured folders...</p>
          ) : systemInfo.isError ? (
            <p className="field__error" role="alert">
              Configured folders are unavailable: {getApiErrorMessage(systemInfo.error)}
            </p>
          ) : roots.length === 0 ? (
            <p>No configured folders are available for path import.</p>
          ) : (
            <>
              <p>Copy a file from one of the folders made available by this backend.</p>
              <ImportPathDialog pid={pid} roots={roots} disabled={archived} />
            </>
          )}
        </div>
      </section>
      <section aria-labelledby="source-list-title" className="source-list-section">
        <header className="source-list-section__header">
          <h2 id="source-list-title">Source records</h2>
          <span>{project.data.counts.sources} stored in this Project</span>
        </header>
        {sources.isSuccess ? (
          <p aria-label="Source status summary">
            Records on this page: {pageItems.length}; stored successfully: {statusCounts.stored};
            receiving: {statusCounts.receiving}; failed: {statusCounts.failed}.
          </p>
        ) : null}
        <QueryBoundary
          query={sources}
          loadingLabel="Loading sources..."
          errorTitle="Sources unavailable"
          emptyTitle="No sources yet"
          emptyDescription="Upload an original file or import one from a configured folder."
          isEmpty={(page) => page.items.length === 0}
        >
          {(page) => (
            <>
              <SourceTable sources={page.items} />
              <nav aria-label="Source pages" className="source-pagination">
                <button
                  aria-busy={cursorStack.length > 0 && sources.isFetching}
                  className="button button--secondary"
                  disabled={cursorStack.length === 0 || sources.isFetching}
                  onClick={() => setPageState({ pid, cursors: cursorStack.slice(0, -1) })}
                  type="button"
                >
                  Previous page
                </button>
                {page.next_cursor ? (
                  <button
                    aria-busy={sources.isFetching}
                    className="button button--secondary"
                    disabled={sources.isFetching}
                    onClick={() => {
                      const nextCursor = page.next_cursor;
                      if (nextCursor) setPageState({ pid, cursors: [...cursorStack, nextCursor] });
                    }}
                    type="button"
                  >
                    Next page
                  </button>
                ) : null}
              </nav>
            </>
          )}
        </QueryBoundary>
      </section>
    </div>
  );
}
