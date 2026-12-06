import type { ReactNode } from "react";
import type { SystemInfoResponse } from "../../api/contracts";
import { getApiErrorMessage, isBackendUnavailable } from "../../api/errors";
import { useBackendStatus } from "../../api/useBackendStatus";
import { useSystemInfo } from "../../api/useSystemInfo";
import { BackendOfflineNotice } from "../../app/BackendOfflineNotice";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { QueryBoundary } from "../../components/QueryBoundary";
import { formatBytes } from "../../lib/format";

function Detail({ label, value }: { label: string; value: ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </>
  );
}

function RuntimeDetails({ info }: { info: SystemInfoResponse }) {
  return (
    <>
      <section className="system-section" aria-labelledby="runtime-title">
        <h2 id="runtime-title">Runtime information</h2>
        <dl className="diagnostic-list">
          <Detail label="Application version" value={info.app_version} />
          <Detail label="Python" value={info.python} />
          <Detail label="DuckDB" value={info.duckdb} />
          <Detail label="PyArrow" value={info.pyarrow} />
          <Detail label="LLM mode" value={info.llm_mode} />
          <Detail label="Browser Upload" value={formatBytes(info.limits.max_upload_bytes)} />
          <Detail label="Local Import" value={formatBytes(info.limits.sync_import_max_bytes)} />
          <Detail label="Maximum rows per page" value={info.limits.max_rows_page} />
          <Detail label="Sniff sample rows" value={info.limits.sniff_sample_rows} />
        </dl>
      </section>

      <section className="system-section" aria-labelledby="import-roots-title">
        <h2 id="import-roots-title">Import roots</h2>
        {info.import_roots.length > 0 ? (
          <ul className="import-root-list">
            {info.import_roots.map((root) => (
              <li key={root.id}>
                {root.label}
                <small>Identifier: {root.id}</small>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState
            title="No import roots configured"
            description="Local-path imports are currently unavailable."
          />
        )}
      </section>
    </>
  );
}

export function SystemStatusPage() {
  const health = useBackendStatus();
  const systemInfo = useSystemInfo(health.isSuccess);

  return (
    <section className="system-page" aria-labelledby="system-status-title">
      <header className="page-heading">
        <h1 id="system-status-title">System status</h1>
        <p>Live diagnostics from the local system API.</p>
      </header>

      {health.isPending ? (
        <p className="query-loading" role="status" aria-live="polite">
          Checking backend availability...
        </p>
      ) : null}

      {health.isError ? (
        isBackendUnavailable(health.error) ? (
          <BackendOfflineNotice
            onRetry={() => void health.refetch()}
            isRetrying={health.isFetching}
          />
        ) : (
          <ErrorPanel
            title="Health check failed"
            message={getApiErrorMessage(health.error)}
            onRetry={() => void health.refetch()}
          />
        )
      ) : null}

      {health.isSuccess ? (
        <>
          <section className="system-section" aria-labelledby="backend-health-title">
            <h2 id="backend-health-title">Backend health</h2>
            <dl className="diagnostic-list">
              <Detail label="Status" value={health.data.status} />
              <Detail label="API version" value={health.data.api_version} />
            </dl>
          </section>
          <QueryBoundary
            query={systemInfo}
            loadingLabel="Loading system information..."
            errorTitle="System information unavailable"
          >
            {(info) => <RuntimeDetails info={info} />}
          </QueryBoundary>
        </>
      ) : null}
    </section>
  );
}
