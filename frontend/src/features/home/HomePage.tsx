import { useSearchParams } from "react-router";
import { EmptyState } from "../../components/EmptyState";
import { useSessions } from "../projects/hooks";
import { getArchivedCursor, withArchivedCursor } from "../../lib/searchParams";
import { ArchivedSessionsPanel } from "./ArchivedSessionsPanel";
import { CreateSessionForm } from "./CreateSessionForm";

export function HomePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const cursor = getArchivedCursor(searchParams);
  const activeSessions = useSessions("active");
  const archivedSessions = useSessions("archived", cursor);
  const firstRun =
    !cursor &&
    activeSessions.isSuccess &&
    archivedSessions.isSuccess &&
    activeSessions.data.items.length === 0 &&
    archivedSessions.data.items.length === 0;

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
