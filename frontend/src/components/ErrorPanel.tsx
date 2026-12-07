import { useId } from "react";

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
  const titleId = useId();

  return (
    <section className="error-panel" role="alert" aria-labelledby={titleId}>
      <h2 id={titleId}>{title}</h2>
      <p>{message}</p>
      {onRetry ? (
        <button className="button" type="button" onClick={onRetry}>
          {retryLabel}
        </button>
      ) : null}
    </section>
  );
}
