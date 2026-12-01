interface ErrorPanelProps {
  title: string;
  message: string;
  onRetry?: () => void;
  retryLabel?: string;
}

export function ErrorPanel({
  title,
  message,
  onRetry,
  retryLabel = "Retry",
}: ErrorPanelProps) {
  return (
    <section className="error-panel" role="alert" aria-labelledby="error-panel-title">
      <h2 id="error-panel-title">{title}</h2>
      <p>{message}</p>
      {onRetry ? (
        <button className="button" type="button" onClick={onRetry}>
          {retryLabel}
        </button>
      ) : null}
    </section>
  );
}
