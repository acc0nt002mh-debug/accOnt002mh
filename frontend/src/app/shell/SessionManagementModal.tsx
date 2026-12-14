import { useState } from "react";
import { useNavigate } from "react-router";
import { getApiErrorMessage } from "../../api/errors";
import type { ProjectOut } from "../../api/contracts";
import { ErrorPanel } from "../../components/ErrorPanel";
import { ModalDialog } from "../../components/ModalDialog";
import { QueryBoundary } from "../../components/QueryBoundary";
import { SessionListItem } from "../../components/SessionListItem";
import { useArchiveProject, useProjects } from "../../features/projects/hooks";

interface SessionManagementModalProps {
  activeProject?: ProjectOut;
  onClose: () => void;
}

export function SessionManagementModal({ activeProject, onClose }: SessionManagementModalProps) {
  const activeProjects = useProjects("active");
  const archiveProject = useArchiveProject();
  const navigate = useNavigate();
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const [archiveError, setArchiveError] = useState<string | null>(null);

  function selectProject() {
    onClose();
  }

  function archive(pid: string) {
    setArchiveError(null);
    archiveProject.mutate(
      { pid },
      {
        onSuccess: () => {
          setConfirmingId(null);
          if (pid === activeProject?.id) {
            onClose();
            void navigate("/");
          }
        },
        onError: (error) => setArchiveError(getApiErrorMessage(error)),
      },
    );
  }

  return (
    <ModalDialog
      className="session-management-dialog"
      closeDisabled={archiveProject.isPending}
      description="Projects keep Sources and Data Engineering work together. Choose a Project or archive one you no longer need."
      open
      onClose={onClose}
      title="Projects"
      footer={(
        <button
          className="button button--secondary"
          onClick={() => {
            onClose();
            void navigate("/", { state: { focusCreateProject: true } });
          }}
          type="button"
        >
          + New Project
        </button>
      )}
    >
      {archiveError ? <ErrorPanel title="Could not archive Project" message={archiveError} /> : null}
        <QueryBoundary
          query={activeProjects}
          loadingLabel="Loading Projects..."
          emptyTitle="No active Projects"
          errorTitle="Projects unavailable"
          isEmpty={(page) => page.items.length === 0}
        >
          {(page) => (
            <ul className="session-list session-list--modal">
              {page.items.map((project) => (
                <SessionListItem
                  key={project.id}
                  project={project}
                  isActive={project.id === activeProject?.id}
                  onSelect={selectProject}
                >
                  {confirmingId === project.id ? (
                    <span className="session-list-item__actions">
                      <span>
                        Archive Project? Its Sources and workflow history remain stored and it can be restored.
                      </span>
                      <button
                        className="button button--danger"
                        disabled={archiveProject.isPending}
                        onClick={() => archive(project.id)}
                        type="button"
                      >
                        {archiveProject.isPending ? "Archiving..." : "Archive"}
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
    </ModalDialog>
  );
}
