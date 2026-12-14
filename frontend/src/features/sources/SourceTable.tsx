import type { ReactNode } from "react";
import type { SourceOut } from "../../api/contracts";
import { DisclosureDialog } from "../../components/DisclosureDialog";
import { HashText } from "../../components/HashText";

function formatSize(size: number | null | undefined, status: SourceOut["status"]): string {
  if (size === null || size === undefined) return status === "failed" ? "Unavailable" : "Pending";
  if (size < 1024) return `${size} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = size;
  let unitIndex = -1;
  do {
    value /= 1024;
    unitIndex += 1;
  } while (value >= 1024 && unitIndex < units.length - 1);
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[unitIndex]}`;
}

function integrityLabel(status: SourceOut["integrity_status"]): string {
  switch (status) {
    case "ok": return "Hash matches";
    case "mismatch": return "Hash mismatch";
    case "unverified": return "Not checked";
  }
}

interface SourceTableProps {
  sources: SourceOut[];
  renderDatasetVersion?: (source: SourceOut) => ReactNode;
  renderActions?: (source: SourceOut) => ReactNode;
}

export function SourceTable({ sources, renderDatasetVersion, renderActions }: SourceTableProps) {
  return (
    <div className="source-table__container">
      <table className="source-table">
        <caption className="visually-hidden">Source records in this Project</caption>
        <thead>
          <tr>
            <th scope="col">Source</th>
            <th scope="col">Size</th>
            <th scope="col">Format</th>
            <th scope="col">Intake</th>
            <th scope="col">Integrity</th>
            <th scope="col">Dataset Version</th>
            <th scope="col">Actions</th>
          </tr>
        </thead>
        <tbody>
          {sources.map((source) => (
            <tr id={`source-${source.id}`} key={source.id}>
              <th scope="row" data-label="Source">
                <span className="source-table__name">{source.original_name}</span>
                {source.duplicate_of ? (
                  <span className="source-table__duplicate">
                    Duplicate content of another Source in this Project
                  </span>
                ) : null}
                <DisclosureDialog
                  title="Source details"
                  triggerClassName="source-table__details-trigger"
                  triggerLabel="Source details"
                >
                  <dl className="source-table__details-list">
                    <div>
                      <dt>SHA-256</dt>
                      <dd>{source.sha256 ? <HashText value={source.sha256} /> : "Not available"}</dd>
                    </div>
                    <div><dt>Added via</dt><dd>{source.imported_via === "local_path" ? "Configured folder" : "Upload"}</dd></div>
                    <div><dt>Added</dt><dd><time dateTime={source.created_at}>{source.created_at}</time></dd></div>
                  </dl>
                </DisclosureDialog>
              </th>
              <td data-label="Size">{formatSize(source.size_bytes, source.status)}</td>
              <td data-label="Format">{source.detected_format.toUpperCase()}</td>
              <td data-label="Intake">
                <span className={`source-status source-status--${source.status}`}>{source.status}</span>
              </td>
              <td data-label="Integrity">
                <span className={`source-integrity source-integrity--${source.integrity_status}`}>
                  {integrityLabel(source.integrity_status)}
                </span>
              </td>
              <td data-label="Dataset Version" className="source-table__dataset">
                {renderDatasetVersion?.(source) ?? "Not started"}
              </td>
              <td data-label="Actions" className="source-table__actions">
                {renderActions?.(source) ?? "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
