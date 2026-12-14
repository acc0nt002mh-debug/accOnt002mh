import { Link, useParams } from "react-router";
import { getApiErrorMessage } from "../../api/errors";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { useDatasetVersions, useProjectDataset } from "./hooks";

export function DatasetPage() {
  const { pid, did } = useParams();
  const dataset = useProjectDataset(pid, did);
  const versions = useDatasetVersions(pid, did);

  if (!pid || !did) return <EmptyState title="Dataset not found" description="The Project or Dataset ID is missing from this route." />;
  if (dataset.isPending) return <p className="query-loading" role="status">Loading Dataset...</p>;
  if (dataset.isError) return <ErrorPanel title="Dataset unavailable" message={getApiErrorMessage(dataset.error)} onRetry={() => void dataset.refetch()} />;

  const sourcesPath = `/p/${encodeURIComponent(pid)}/sources?datasetId=${encodeURIComponent(did)}`;
  return (
    <div className="dataset-detail-page">
      <header className="page-heading dataset-detail-page__heading">
        <div>
          <Link to={`/p/${encodeURIComponent(pid)}/datasets`}>Datasets</Link>
          <h1>{dataset.data.name}</h1>
          {dataset.data.description ? <p>{dataset.data.description}</p> : null}
        </div>
        <Link className="button" to={sourcesPath}>Create Version from a Source</Link>
      </header>
      <section className="source-list-section" aria-labelledby="dataset-versions-title">
        <h2 id="dataset-versions-title">Version history</h2>
        <p>Each Version is immutable and identifies its original Source.</p>
        {versions.isPending ? <p className="query-loading" role="status">Loading Version history...</p> : null}
        {versions.isError ? <ErrorPanel title="Version history unavailable" message={getApiErrorMessage(versions.error)} onRetry={() => void versions.refetch()} /> : null}
        {versions.isSuccess && versions.data.length === 0 ? (
          <EmptyState title="No Versions yet" description="Choose a stored Source and create the first Dataset Version." />
        ) : null}
        {versions.isSuccess && versions.data.length > 0 ? (
          <div className="source-table__scroll">
            <table aria-label="Dataset Version history" className="source-table dataset-version-history">
              <thead><tr><th scope="col">Version</th><th scope="col">Rows</th><th scope="col">Columns</th><th scope="col">Source ID</th><th scope="col">Created</th><th scope="col">Details</th></tr></thead>
              <tbody>{versions.data.map((version) => (
                <tr key={version.id}>
                  <th scope="row">Version {version.version_number}</th>
                  <td>{version.row_count.toLocaleString()}</td>
                  <td>{version.column_count}</td>
                  <td><code>{version.source_id}</code></td>
                  <td><time dateTime={version.created_at}>{new Date(version.created_at).toLocaleString()}</time></td>
                  <td><Link to={`/p/${encodeURIComponent(pid)}/datasets/${encodeURIComponent(did)}/versions/${encodeURIComponent(version.id)}`}>Open Version</Link></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : null}
      </section>
    </div>
  );
}
