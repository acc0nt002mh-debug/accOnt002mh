import { Outlet } from "react-router";
import type { CSSProperties } from "react";
import { useShellLayout } from "./useShellLayout";
import { ActivityBar } from "./ActivityBar";
import { ShellLayoutProvider } from "./ShellLayoutProvider";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";
import { useActiveSessionId } from "./useActiveSessionId";

export function AppShell() {
  return (
    <ShellLayoutProvider>
      <ShellContent />
    </ShellLayoutProvider>
  );
}

function ShellContent() {
  const activeSessionId = useActiveSessionId();
  const { sidebarCollapsed, sidebarWidth } = useShellLayout();
  return (
    <div className="app-shell">
      <TopBar />
      <div
        className={`app-shell__layout${sidebarCollapsed ? " app-shell__layout--collapsed" : ""}`}
        style={{ "--sidebar-width": `${sidebarWidth}px` } as CSSProperties}
      >
        <ActivityBar hasActiveSession={Boolean(activeSessionId)} />
        <Sidebar />
        <main className="app-shell__workspace" id="main-content" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
