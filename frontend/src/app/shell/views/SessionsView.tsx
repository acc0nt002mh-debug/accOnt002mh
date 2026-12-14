import { useState } from "react";
import { useNavigate } from "react-router";
import { EmptyState } from "../../../components/EmptyState";
import { QueryBoundary } from "../../../components/QueryBoundary";
import { SessionListItem } from "../../../components/SessionListItem";
import { useProjects } from "../../../features/projects/hooks";
import { useActiveProjectId } from "../useActiveSessionId";

export function SessionsView() {
  const [search, setSearch] = useState("");
  const activeProjectId = useActiveProjectId();
  const sessions = useProjects("active");
  const navigate = useNavigate();
  const searchTerm = search.trim().toLowerCase();

  return (
    <section aria-labelledby="sidebar-view-title" className="sidebar-view">
      <div className="sessions-view__controls">
        <div className="session-search">
          <label className="field__label" htmlFor="projects-search">
            Search Projects
          </label>
          <div className="session-search__input-row">
            <input
              aria-describedby="projects-search-help"
              className="field__input"
              id="projects-search"
              onChange={(event) => setSearch(event.currentTarget.value)}
              placeholder="Search loaded Projects"
              type="search"
              value={search}
            />
            {search ? (
              <button
                aria-label="Clear Project search"
                className="button button--secondary session-search__clear"
                onClick={() => setSearch("")}
                title="Clear Project search"
                type="button"
              >
                Clear
              </button>
            ) : null}
          </div>
          <p className="session-search__help" id="projects-search-help">
            Filters the active Projects currently loaded on this page.
          </p>
        </div>
        <button
          className="button sidebar-create-session"
          onClick={() => void navigate("/", { state: { focusCreateProject: true } })}
          type="button"
        >
          Create Project
        </button>
      </div>
      <QueryBoundary
        query={sessions}
        loadingLabel="Loading Projects..."
        emptyTitle="No active Projects"
        emptyDescription="Create a Project to keep Sources and workflow work together."
        isEmpty={(page) => page.items.length === 0}
        errorTitle="Projects unavailable"
      >
        {(page) => {
          const filteredSessions = page.items.filter((project) =>
            project.name.toLowerCase().includes(searchTerm),
          );
          if (searchTerm && filteredSessions.length === 0) {
            return (
              <EmptyState
                title="No matching Projects"
                description={`No loaded active Projects match “${search.trim()}”. Clear your search or try a different name.`}
              />
            );
          }
          return (
            <ul className="session-list">
              {filteredSessions.map((project) => (
                <SessionListItem
                  key={project.id}
                  project={project}
                  isActive={project.id === activeProjectId}
                />
              ))}
            </ul>
          );
        }}
      </QueryBoundary>
    </section>
  );
}
