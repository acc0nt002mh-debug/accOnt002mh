import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiProblemError, getApiErrorMessage } from "../../api/errors";
import { useSystemInfo } from "../../api/useSystemInfo";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { QueryBoundary } from "../../components/QueryBoundary";
import { useProject } from "../projects/hooks";
import { useProjectDatasets } from "../datasets/hooks";
import { ArchivedBanner } from "../projects/ArchivedBanner";
import { useProjectSources } from "./hooks";
import { SourceIntakeDialog } from "./SourceIntakeDialog";
import { SourceConversionPanel } from "./SourceConversionPanel";

export function SourcesPage() {
  const pid = useParams().pid;
  const project = useProject(pid);
  const datasets = useProjectDatasets(pid, project.isSuccess);
  const [searchParams, setSearchParams] = useSearchParams();
  const [intakeState, setIntakeState] = useState<{ pid: string | undefined; open: boolean }>({
    pid,
    open: false,
  });
  const intakeOpen = intakeState.pid === pid && intakeState.open;
  const activeIntakes = useRef({ quick: false, resumable: false });
  const intakeTrigger = useRef<HTMLButtonElement>(null);
  const wasIntakeOpen = useRef(false);
  const [pageState, setPageState] = useState<{ pid: string | undefined; cursors: string[] }>({
    pid,
    cursors: [],
  });
  const cursorStack = pageState.pid === pid ? pageState.cursors : [];
  const cursor = cursorStack[cursorStack.length - 1];
  const sources = useProjectSources(pid, cursor, project.isSuccess);
  const systemInfo = useSystemInfo(project.isSuccess);
  const requestedDatasetId = searchParams.get("datasetId") ?? "";
  const selectedDatasetId = datasets.data?.some((dataset) => dataset.id === requestedDatasetId)
    ? requestedDatasetId
    : undefined;

  const updateIntakeActivity = useCallback((key: "quick" | "resumable", busy: boolean) => {
    activeIntakes.current[key] = busy;
    if (busy) setIntakeState({ pid, open: true });
  }, [pid]);

  useEffect(() => {
    if (wasIntakeOpen.current && !intakeOpen) intakeTrigger.current?.focus();
    wasIntakeOpen.current = intakeOpen;
  }, [intakeOpen]);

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

  return (
    <div className="sources-page">
      <header className="page-heading sources-page__heading">
        <div>
          <Link className="sources-page__back" to={`/p/${encodeURIComponent(pid)}`}>
            {project.data.name}
          </Link>
          <h1>Sources</h1>
          <p>Manage original files and create immutable Dataset Versions for this Project.</p>
        </div>
        <button
          aria-controls="add-sources"
          aria-expanded={intakeOpen}
          aria-haspopup="dialog"
          className="button sources-page__add"
          onClick={() => setIntakeState({ pid, open: true })}
          ref={intakeTrigger}
          type="button"
        >
          Add sources
        </button>
      </header>
      <SourceIntakeDialog
        key={pid}
        disabled={archived}
        limitsError={systemInfo.isError ? getApiErrorMessage(systemInfo.error) : undefined}
        maxUploadBytes={systemInfo.data?.limits?.max_upload_bytes}
        onActivityChange={updateIntakeActivity}
        onClose={() => {
          if (!activeIntakes.current.quick && !activeIntakes.current.resumable) setIntakeState({ pid, open: false });
        }}
        open={intakeOpen}
        pid={pid}
        roots={roots}
      />
      {archived ? <ArchivedBanner pid={pid} /> : null}
      <section className="source-overview" aria-label="Project source overview">
        <dl>
          <div><dt>Source records</dt><dd>{project.data.counts.sources}</dd></div>
          <div><dt>Datasets</dt><dd>{project.data.counts.datasets}</dd></div>
          <div><dt>Valid Dataset Versions</dt><dd>{project.data.counts.valid_versions}</dd></div>
        </dl>
      </section>
      <section className="dataset-target" aria-labelledby="dataset-target-title">
        <div>
          <h2 id="dataset-target-title">Dataset target</h2>
          <p>Sources remain independent. Choose where a conversion creates its next immutable Version.</p>
        </div>
        <label className="field__label" htmlFor="dataset-target">Create Versions in</label>
        <select
          className="field__input"
          disabled={datasets.isPending || datasets.isError || datasets.data?.length === 0}
          id="dataset-target"
          onChange={(event) => {
            const next = new URLSearchParams(searchParams);
            if (event.currentTarget.value) next.set("datasetId", event.currentTarget.value);
            else next.delete("datasetId");
            setSearchParams(next, { replace: true });
          }}
          value={selectedDatasetId ?? ""}
        >
          <option value="">Select a Dataset</option>
          {datasets.data?.map((dataset) => <option key={dataset.id} value={dataset.id}>{dataset.name}</option>)}
        </select>
        {datasets.isPending ? <p className="query-loading" role="status">Loading Datasets...</p> : null}
        {datasets.isError ? <p className="field__error" role="alert">Datasets are unavailable: {getApiErrorMessage(datasets.error)}</p> : null}
        {datasets.isSuccess && datasets.data.length === 0 ? (
          <p>Create a Dataset before converting a Source. <Link to={`/p/${encodeURIComponent(pid)}/datasets`}>Create Dataset</Link></p>
        ) : null}
        {datasets.isSuccess && datasets.data.length > 0 ? <Link to={`/p/${encodeURIComponent(pid)}/datasets`}>Manage Datasets</Link> : null}
      </section>
      <section aria-labelledby="source-list-title" className="source-list-section">
        <header className="source-list-section__header">
          <h2 id="source-list-title">Source records</h2>
          <span>Source integrity and Dataset Version state are tracked separately.</span>
        </header>
        <QueryBoundary
          query={sources}
          loadingLabel="Loading sources..."
          errorTitle="Sources unavailable"
          emptyTitle="No sources yet"
          emptyDescription="Use Add sources to add an original file to this Project."
          isEmpty={(page) => page.items.length === 0}
        >
          {(page) => (
            <>
              <SourceConversionPanel pid={pid} datasetId={selectedDatasetId} sources={page.items} disabled={archived} />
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
