import { useEffect } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router";
import { EmptyState } from "../../components/EmptyState";
import { useProjects } from "../projects/hooks";
import { getArchivedCursor, withArchivedCursor } from "../../lib/searchParams";
import { ArchivedSessionsPanel } from "./ArchivedSessionsPanel";
import { CreateSessionForm } from "./CreateSessionForm";

export function HomePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const focusCreateProject =
    (location.state as { focusCreateProject?: boolean } | null)?.focusCreateProject === true;
  const cursor = getArchivedCursor(searchParams);
  const activeProjects = useProjects("active");
  const archivedProjects = useProjects("archived", cursor);
  const firstRun =
    !cursor &&
    activeProjects.isSuccess &&
    archivedProjects.isSuccess &&
    activeProjects.data.items.length === 0 &&
    archivedProjects.data.items.length === 0;

  useEffect(() => {
    if (!focusCreateProject) return;
    document.getElementById("project-name")?.focus();
    void navigate(
      { pathname: location.pathname, search: location.search, hash: location.hash },
      { replace: true, state: null },
    );
  }, [focusCreateProject, location.hash, location.pathname, location.search, navigate]);

  return (
    <div className="home-page">
      <header className="page-heading">
        <h1>Projects</h1>
        <p>Projects keep your Sources and Data Engineering work together.</p>
      </header>
      {firstRun ? (
        <EmptyState
          title="No active Projects yet"
          description="Create a Project to add Sources and begin the Data Engineering workflow."
        />
      ) : null}
      <CreateSessionForm />
      <ArchivedSessionsPanel
        cursor={cursor}
        query={archivedProjects}
        onNextPage={(nextCursor) =>
          setSearchParams(withArchivedCursor(searchParams, nextCursor), { preventScrollReset: true })
        }
        onFirstPage={() =>
          setSearchParams(withArchivedCursor(searchParams), { preventScrollReset: true })
        }
      />
    </div>
  );
}
