import { useState } from "react";
import { getApiErrorMessage } from "../../api/errors";
import type { ProjectOut } from "../../api/contracts";
import { SessionListItem } from "../../components/SessionListItem";
import { useRestoreSession } from "../projects/hooks";

export function ArchivedSessionRow({ project }: { project: ProjectOut }) {
  const restoreSession = useRestoreSession();
  const [error, setError] = useState<string | null>(null);

  return (
    <SessionListItem isActive={false} project={project}>
      <span className="session-list-item__actions">
        <button
          className="button button--secondary"
          disabled={restoreSession.isPending}
          onClick={() => {
            setError(null);
            restoreSession.mutate(
              { pid: project.id },
              { onError: (cause) => setError(getApiErrorMessage(cause)) },
            );
          }}
          type="button"
        >
          {restoreSession.isPending ? "Restoring..." : "Restore"}
        </button>
        {error ? <span className="field__error" role="alert">{error}</span> : null}
      </span>
    </SessionListItem>
  );
}
