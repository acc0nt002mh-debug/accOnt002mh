import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { getApiErrorMessage } from "../../api/errors";
import type { ProjectOut } from "../../api/contracts";
import { ErrorPanel } from "../../components/ErrorPanel";
import { QueryBoundary } from "../../components/QueryBoundary";
import { SessionListItem } from "../../components/SessionListItem";
import { useArchiveSession, useSessions } from "../../features/projects/hooks";

interface SessionManagementModalProps {
  activeProject: ProjectOut;
  onClose: () => void;
}

export function SessionManagementModal({ activeProject, onClose }: SessionManagementModalProps) {
  const activeSessions = useSessions("active");
  const archiveSession = useArchiveSession();
  const navigate = useNavigate();
  const dialogRef = useRef<HTMLDivElement>(null);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const [archiveError, setArchiveError] = useState<string | null>(null);

  useEffect(() => {
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = dialogRef.current;
    const focusable = () =>
      Array.from(
        dialog?.querySelectorAll<HTMLElement>(
          'a[href], button:not(:disabled), input:not(:disabled), [tabindex]:not([tabindex="-1"])',
        ) ?? [],
      );
    focusable()[0]?.focus();

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      } else if (event.key === "Tab") {
        const items = focusable();
        if (items.length === 0) {
          event.preventDefault();
          dialog?.focus();
        } else if (event.shiftKey && document.activeElement === items[0]) {
          event.preventDefault();
          items[items.length - 1]?.focus();
        } else if (!event.shiftKey && document.activeElement === items[items.length - 1]) {
          event.preventDefault();
          items[0]?.focus();
        }
      }
    }

    dialog?.addEventListener("keydown", onKeyDown);
    return () => {
      dialog?.removeEventListener("keydown", onKeyDown);
      previousFocus?.focus();
    };
  }, [onClose]);

  function selectProject() {
    onClose();
  }

  function archive(pid: string) {
    setArchiveError(null);
    archiveSession.mutate(
      { pid },
      {
        onSuccess: () => {
          setConfirmingId(null);
          if (pid === activeProject.id) {
            onClose();
            void navigate("/");
          }
        },
        onError: (error) => setArchiveError(getApiErrorMessage(error)),
      },
    );
  }

  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        aria-labelledby="session-management-title"
        aria-describedby="session-management-description"
        aria-modal="true"
        className="session-modal"
        ref={dialogRef}
        role="dialog"
        tabIndex={-1}
      >
        <header className="session-modal__header">
          <h2 id="session-management-title">Sessions</h2>
          <button aria-label="Close session management" className="icon-button" onClick={onClose} type="button">
            <span aria-hidden="true">×</span>
          </button>
        </header>
        <p className="session-modal__intro" id="session-management-description">
          Switch sessions or archive one you no longer need.
        </p>
        {archiveError ? <ErrorPanel title="Could not archive session" message={archiveError} /> : null}
        <QueryBoundary
          query={activeSessions}
          loadingLabel="Loading sessions..."
          emptyTitle="No active sessions"
          errorTitle="Sessions unavailable"
          isEmpty={(page) => page.items.length === 0}
        >
          {(page) => (
            <ul className="session-list session-list--modal">
              {page.items.map((project) => (
                <SessionListItem
                  key={project.id}
                  project={project}
                  isActive={project.id === activeProject.id}
                  onSelect={selectProject}
                >
                  {confirmingId === project.id ? (
                    <span className="session-list-item__actions">
                      <span>
                        Archive session? Archived sessions stay stored and can be restored.
                      </span>
                      <button
                        className="button button--danger"
                        disabled={archiveSession.isPending}
                        onClick={() => archive(project.id)}
                        type="button"
                      >
                        {archiveSession.isPending ? "Archiving..." : "Archive"}
                      </button>
                      <button
                        className="button button--secondary"
                        onClick={() => {
                          setArchiveError(null);
                          setConfirmingId(null);
                        }}
                        type="button"
                      >
                        Cancel
                      </button>
                    </span>
                  ) : (
                    <button
                      aria-label={`Archive ${project.name}`}
                      className="button button--secondary"
                      onClick={() => {
                        setArchiveError(null);
                        setConfirmingId(project.id);
                      }}
                      type="button"
                    >
                      Archive
                    </button>
                  )}
                </SessionListItem>
              ))}
            </ul>
          )}
        </QueryBoundary>
        <footer className="session-modal__footer">
          <button
            className="button button--secondary"
            onClick={() => {
              onClose();
              void navigate("/");
            }}
            type="button"
          >
            + New Session
          </button>
        </footer>
      </div>
    </div>
  );
}
