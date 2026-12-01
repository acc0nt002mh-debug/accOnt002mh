interface BackendOfflineNoticeProps {
  onRetry: () => void;
  isRetrying?: boolean;
}

export function BackendOfflineNotice({
  onRetry,
  isRetrying = false,
}: BackendOfflineNoticeProps) {
  return (
    <section className="offline-notice" role="alert" aria-labelledby="offline-title">
      <h2 id="offline-title">Backend unavailable</h2>
      <p>
        The local backend could not be reached. System diagnostics will be available when the
        backend responds.
      </p>
      <button className="button" type="button" onClick={onRetry} disabled={isRetrying}>
        {isRetrying ? "Retrying..." : "Retry connection"}
      </button>
    </section>
  );
}
