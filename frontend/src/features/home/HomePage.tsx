import { useEffect } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router";
import { EmptyState } from "../../components/EmptyState";
import { useSessions } from "../projects/hooks";
import { getArchivedCursor, withArchivedCursor } from "../../lib/searchParams";
import { ArchivedSessionsPanel } from "./ArchivedSessionsPanel";
import { CreateSessionForm } from "./CreateSessionForm";

export function HomePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const focusCreateSession =
    (location.state as { focusCreateSession?: boolean } | null)?.focusCreateSession === true;
  const cursor = getArchivedCursor(searchParams);
  const activeSessions = useSessions("active");
  const archivedSessions = useSessions("archived", cursor);
  const firstRun =
    !cursor &&
    activeSessions.isSuccess &&
    archivedSessions.isSuccess &&
    activeSessions.data.items.length === 0 &&
    archivedSessions.data.items.length === 0;

  useEffect(() => {
    if (!focusCreateSession) return;
    document.getElementById("session-name")?.focus();
    void navigate(
      { pathname: location.pathname, search: location.search, hash: location.hash },
      { replace: true, state: null },
    );
  }, [focusCreateSession, location.hash, location.pathname, location.search, navigate]);

  return (
    <div className="home-page">
      <header className="page-heading">
        <h1>Home</h1>
        <p>Create a session or restore an archived session.</p>
      </header>
      {firstRun ? (
        <EmptyState
          title="Start your first session"
          description="Create a session to begin working with your project."
        />
      ) : null}
      <CreateSessionForm />
      <ArchivedSessionsPanel
        cursor={cursor}
        query={archivedSessions}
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
