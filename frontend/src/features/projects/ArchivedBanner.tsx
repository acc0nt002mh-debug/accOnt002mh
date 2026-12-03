import { useState } from "react";
import { getApiErrorMessage } from "../../api/errors";
import { useRestoreSession } from "./hooks";

export function ArchivedBanner({ pid }: { pid: string }) {
  const restoreSession = useRestoreSession();
  const [error, setError] = useState<string | null>(null);

  return (
    <section aria-labelledby="archived-project-title" className="archived-banner">
      <h2 id="archived-project-title">This session is archived and read-only</h2>
      <p>Restore this session to make it active again.</p>
      <button
        className="button"
        disabled={restoreSession.isPending}
        onClick={() => {
          setError(null);
          restoreSession.mutate(
            { pid },
            { onError: (cause) => setError(getApiErrorMessage(cause)) },
          );
        }}
        type="button"
      >
        {restoreSession.isPending ? "Restoring..." : "Restore"}
      </button>
      {error ? <p className="field__error" role="alert">{error}</p> : null}
    </section>
  );
}
