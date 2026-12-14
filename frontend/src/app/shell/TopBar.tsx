import { Link, useLocation, useParams } from "react-router";
import { useProject } from "../../features/projects/hooks";
import { useActiveProjectId } from "./useActiveSessionId";
import { SessionSwitcher } from "./SessionSwitcher";

export function TopBar() {
  const activeProjectId = useActiveProjectId();
  const project = useProject(activeProjectId);
  const location = useLocation();
  const { pid } = useParams();
  const route = location.pathname.split("/").filter(Boolean);
  const isSystemPage = route[0] === "system";
  const pageLabel = route[2] === "sources"
    ? "Sources"
    : route[2] === "datasets"
      ? "Dataset Version"
      : route[0] === "system"
        ? "System status"
        : null;

  return (
    <header className="topbar">
      <Link aria-label="X-AgenticDB home" className="topbar__brand" to="/">X-AgenticDB</Link>
      <nav aria-label="Breadcrumb" className="breadcrumbs">
        <ol>
          <li>
            {pid || isSystemPage ? <Link to="/">Projects</Link> : <span aria-current="page">Projects</span>}
          </li>
          {pid ? (
            <li>
              {pageLabel
                ? <Link to={`/p/${encodeURIComponent(pid)}`}>{project.data?.name ?? "Project"}</Link>
                : <span aria-current="page">{project.data?.name ?? "Project"}</span>}
            </li>
          ) : null}
          {pageLabel && (pid || isSystemPage) ? <li><span aria-current="page">{pageLabel}</span></li> : null}
        </ol>
      </nav>
      <SessionSwitcher project={project.data} />
    </header>
  );
}
