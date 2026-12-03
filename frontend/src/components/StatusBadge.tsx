import type { ProjectStatus } from "../api/contracts";

export function StatusBadge({ status }: { status: ProjectStatus }) {
  const label = status === "active" ? "Active" : "Archived";
  return <span className={`status-badge status-badge--${status}`}>{label}</span>;
}
