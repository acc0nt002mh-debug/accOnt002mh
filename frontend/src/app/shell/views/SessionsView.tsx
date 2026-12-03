import { useState } from "react";
import { useNavigate } from "react-router";
import { EmptyState } from "../../../components/EmptyState";
import { QueryBoundary } from "../../../components/QueryBoundary";
import { SessionListItem } from "../../../components/SessionListItem";
import { useSessions } from "../../../features/projects/hooks";
import { useActiveSessionId } from "../useActiveSessionId";

export function SessionsView() {
  const [search, setSearch] = useState("");
  const activeSessionId = useActiveSessionId();
  const sessions = useSessions("active");
  const navigate = useNavigate();
  const searchTerm = search.trim().toLowerCase();

  return (
    <section aria-labelledby="sidebar-view-title" className="sidebar-view">
      <div className="sessions-view__controls">
        <div className="session-search">
          <label className="field__label" htmlFor="sessions-search">
            Search sessions
          </label>
          <div className="session-search__input-row">
            <input
              aria-describedby="sessions-search-help"
              className="field__input"
              id="sessions-search"
              onChange={(event) => setSearch(event.currentTarget.value)}
              placeholder="Search loaded sessions"
              type="search"
              value={search}
            />
            {search ? (
              <button
                aria-label="Clear session search"
                className="button button--secondary session-search__clear"
                onClick={() => setSearch("")}
                title="Clear session search"
                type="button"
              >
                Clear
              </button>
            ) : null}
          </div>
          <p className="session-search__help" id="sessions-search-help">
            Filters the active sessions currently loaded on this page.
          </p>
        </div>
        <button
          className="button sidebar-create-session"
          onClick={() => void navigate("/", { state: { focusCreateSession: true } })}
          type="button"
        >
          Create session
        </button>
      </div>
      <QueryBoundary
        query={sessions}
        loadingLabel="Loading sessions..."
        emptyTitle="No active sessions"
        emptyDescription="Create a session from Home to begin."
        isEmpty={(page) => page.items.length === 0}
        errorTitle="Sessions unavailable"
      >
        {(page) => {
          const filteredSessions = page.items.filter((project) =>
            project.name.toLowerCase().includes(searchTerm),
          );
          if (searchTerm && filteredSessions.length === 0) {
            return (
              <EmptyState
                title="No matching sessions"
                description={`No loaded active sessions match “${search.trim()}”. Clear your search or try a different name.`}
              />
            );
          }
          return (
            <ul className="session-list">
              {filteredSessions.map((project) => (
                <SessionListItem
                  key={project.id}
                  project={project}
                  isActive={project.id === activeSessionId}
                />
              ))}
            </ul>
          );
        }}
      </QueryBoundary>
    </section>
  );
}
