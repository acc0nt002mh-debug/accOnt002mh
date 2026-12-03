import { QueryBoundary } from "../../../components/QueryBoundary";
import { SessionListItem } from "../../../components/SessionListItem";
import { useSessions } from "../../../features/projects/hooks";
import { useActiveSessionId } from "../useActiveSessionId";

export function SessionsView() {
  const activeSessionId = useActiveSessionId();
  const sessions = useSessions("active");

  return (
    <section aria-labelledby="sessions-view-title" className="sidebar-view">
      <h2 id="sessions-view-title">Sessions</h2>
      <QueryBoundary
        query={sessions}
        loadingLabel="Loading sessions..."
        emptyTitle="No active sessions"
        emptyDescription="Create a session from Home to begin."
        isEmpty={(page) => page.items.length === 0}
        errorTitle="Sessions unavailable"
      >
        {(page) => (
          <ul className="session-list">
            {page.items.map((project) => (
              <SessionListItem
                key={project.id}
                project={project}
                isActive={project.id === activeSessionId}
              />
            ))}
          </ul>
        )}
      </QueryBoundary>
    </section>
  );
}
