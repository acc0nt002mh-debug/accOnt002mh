import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";
import { useMutation, useQuery } from "@tanstack/react-query";
import { getDatasetVersion, planDatasetAnalysis } from "../../api/client";
import { queryKeys } from "../../api/queryKeys";
import { getApiErrorMessage } from "../../api/errors";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import type { AnalysisPlan } from "../../api/contracts";
import { DatasetVersionWorkflowPanel } from "./DatasetVersionWorkflowPanel";
import { DatasetVersionDeletion } from "./DatasetVersionDeletion";

export function DatasetVersionPage() {
  const { pid, did, vid } = useParams();
  const [intent, setIntent] = useState("");
  const [planResult, setPlanResult] = useState<AnalysisPlan | null>(null);
  const [versionRemoved, setVersionRemoved] = useState(false);
  const [knownVersionNumber, setKnownVersionNumber] = useState<number | null>(null);
  const version = useQuery({
    queryKey: queryKeys.datasetVersion(pid ?? "", did ?? "", vid ?? ""),
    queryFn: ({ signal }) => {
      if (!pid || !did || !vid) throw new Error("A Project, Dataset, and Version ID are required.");
      return getDatasetVersion(pid, did, vid, signal);
    },
    enabled: Boolean(pid && did && vid) && !versionRemoved,
  });
  const planner = useMutation({
    mutationFn: () => {
      if (!pid || !did || !vid) throw new Error("A Project, Dataset, and Version ID are required.");
      return planDatasetAnalysis(pid, did, vid, { user_intent: intent });
    },
    onSuccess: setPlanResult,
  });

  useEffect(() => {
    const currentVersion = version.data?.version.version_number;
    if (currentVersion !== undefined) setKnownVersionNumber(currentVersion);
  }, [version.data?.version.version_number]);

  function submitPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPlanResult(null);
    planner.mutate();
  }

  if (!pid || !did || !vid) return <EmptyState title="Dataset Version not found" description="The route is incomplete." />;
  const detail = version.data?.version;
  const profile = version.data?.profile;
  return (
    <div className="dataset-version-page">
      <header className="page-heading">
        <Link to={`/p/${encodeURIComponent(pid)}/datasets/${encodeURIComponent(did)}`}>Dataset history</Link>
        <h1>{versionRemoved ? "Dataset Version removed" : detail ? `Dataset Version ${detail.version_number}` : "Dataset Version"}</h1>
        {!versionRemoved && detail ? <p>Verified immutable Parquet derived from a preserved Source.</p> : null}
      </header>
      <DatasetVersionDeletion
        datasetId={did}
        projectId={pid}
        versionId={vid}
        versionNumber={knownVersionNumber ?? detail?.version_number ?? 0}
        onLogicalRemovalChange={setVersionRemoved}
      />
      {versionRemoved ? null : version.isPending ? (
        <p className="query-loading" role="status">Loading Dataset Version...</p>
      ) : version.isError ? (
        <ErrorPanel title="Dataset Version unavailable" message={getApiErrorMessage(version.error)} onRetry={() => void version.refetch()} />
      ) : detail && profile ? (
        <>
      <dl className="dataset-version-page__summary">
        <div><dt>Rows</dt><dd>{detail.row_count.toLocaleString()}</dd></div>
        <div><dt>Columns</dt><dd>{detail.column_count}</dd></div>
        <div><dt>Parquet size</dt><dd>{detail.parquet_size_bytes.toLocaleString()} bytes</dd></div>
        <div><dt>Source SHA-256</dt><dd><code>{detail.source_sha256}</code></dd></div>
        <div><dt>Parquet SHA-256</dt><dd><code>{detail.parquet_sha256}</code></dd></div>
      </dl>
      <DatasetVersionWorkflowPanel
        datasetId={did}
        projectId={pid}
        sourceId={detail.source_id}
        versionId={vid}
      />
      <section aria-labelledby="dataset-schema-title" className="source-list-section">
        <h2 id="dataset-schema-title">Verified schema</h2>
        <div className="source-table__scroll dataset-version-page__schema-scroll" role="region" aria-label="Dataset schema" tabIndex={0}>
          <table className="source-table">
            <thead><tr><th scope="col">Column</th><th scope="col">Type</th><th scope="col">Nulls</th><th scope="col">Empty strings</th><th scope="col">Type conflicts</th></tr></thead>
            <tbody>{detail.schema.map((column) => <tr key={column.column_id}>
              <th scope="row">{column.name}</th><td>{column.logical_type}</td><td>{column.null_count.toLocaleString()}</td><td>{column.empty_string_count.toLocaleString()}</td><td>{column.type_conflict_count.toLocaleString()}</td>
            </tr>)}</tbody>
          </table>
        </div>
      </section>
      <section className="source-list-section" aria-labelledby="profile-title">
        <h2 id="profile-title">Dataset profile</h2>
        <p>Computed locally by deterministic DuckDB/PyArrow scans. Statistics include declared accuracy labels.</p>
        <pre className="dataset-version-page__profile">{JSON.stringify(profile, null, 2)}</pre>
      </section>
      <section className="source-list-section" aria-labelledby="planner-title">
        <h2 id="planner-title">Plan an analysis</h2>
        <p>This deterministic proposal tool is separate from the persisted Plan workflow. It uses minimized metadata only, does not call an LLM or run data tools, and does not change data. Proposed tool requests remain subject to approval.</p>
        <form className="source-import-form" onSubmit={submitPlan}>
          <label className="field__label" htmlFor="analysis-intent">Analysis intent</label>
          <textarea
            className="field__input"
            id="analysis-intent"
            maxLength={2000}
            minLength={1}
            onChange={(event) => setIntent(event.currentTarget.value)}
            required
            rows={4}
            value={intent}
          />
          <button className="button" disabled={planner.isPending || !intent.trim()} type="submit">
            {planner.isPending ? "Preparing plan…" : "Prepare plan"}
          </button>
        </form>
        {planner.isError ? <p className="field__error" role="alert">Plan unavailable: {getApiErrorMessage(planner.error)}</p> : null}
        {planResult ? (
          <div aria-label="Proposed analysis plan" className="analysis-plan" role="region">
            <p role="status">Plan prepared locally. Execution has not started; approval is required.</p>
            <p><strong>Intent:</strong> {planResult.user_intent}</p>
            {planResult.uncertainties.map((uncertainty) => <p className="field__error" key={uncertainty}>{uncertainty}</p>)}
            <ol>
              {planResult.tasks.map((task) => (
                <li key={task.task_id}>
                  <strong>{task.title}</strong>
                  <p>{task.expected_outputs.join(", ")}</p>
                  <p>Column references: {task.required_columns.length > 0 ? task.required_columns.join(", ") : "none"}</p>
                  <ul>{task.required_tools.map((tool) => <li key={tool.tool_id}>{tool.tool_id} · {tool.availability}</li>)}</ul>
                </li>
              ))}
            </ol>
            <p>Provider: {planResult.privacy.provider}; remote provider used: no; data queries executed: no.</p>
          </div>
        ) : null}
      </section>
        </>
      ) : null}
    </div>
  );
}
