import { Component, type ReactNode } from "react";
import { ErrorPanel } from "../components/ErrorPanel";

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  failed: boolean;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { failed: false };

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { failed: true };
  }

  render() {
    if (this.state.failed) {
      return (
        <main className="app-shell__main">
          <ErrorPanel
            title="The application could not be displayed"
            message="An unexpected interface error occurred. Reload the page to try again."
          />
        </main>
      );
    }

    return this.props.children;
  }
}
