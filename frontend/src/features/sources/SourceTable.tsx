import type { SourceOut } from "../../api/contracts";
import { HashText } from "../../components/HashText";

function formatSize(size: number | null | undefined): string {
  if (size === null || size === undefined) return "Pending";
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

interface SourceTableProps {
  sources: SourceOut[];
}

export function SourceTable({ sources }: SourceTableProps) {
  return (
    <div className="source-table__scroll" role="region" aria-label="Project sources" tabIndex={0}>
      <table className="source-table">
        <caption className="visually-hidden">Sources stored in this Project</caption>
        <thead>
          <tr>
            <th scope="col">Source</th>
            <th scope="col">Size</th>
            <th scope="col">Format</th>
            <th scope="col">SHA-256</th>
            <th scope="col">Status</th>
            <th scope="col">Integrity</th>
          </tr>
        </thead>
        <tbody>
          {sources.map((source) => (
            <tr key={source.id}>
              <th scope="row">
                <span className="source-table__name">{source.original_name}</span>
                {source.duplicate_of ? (
                  <span className="source-table__duplicate">
                    Duplicate content of source {source.duplicate_of}
                  </span>
                ) : null}
              </th>
              <td>{formatSize(source.size_bytes)}</td>
              <td>{source.detected_format.toUpperCase()}</td>
              <td><HashText value={source.sha256} /></td>
              <td><span className={`source-status source-status--${source.status}`}>{source.status}</span></td>
              <td>{source.integrity_status}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
