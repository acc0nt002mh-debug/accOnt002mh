import type { CSSProperties } from "react";
import { useShellLayout } from "./useShellLayout";
import { SidebarResizeHandle } from "./SidebarResizeHandle";
import { SessionsView } from "./views/SessionsView";
import { WorkflowView } from "./views/WorkflowView";

export function Sidebar() {
  const { activityId, sidebarCollapsed, sidebarWidth } = useShellLayout();

  if (sidebarCollapsed) return null;

  return (
    <aside
      aria-label={`${activityId === "sessions" ? "Sessions" : "Workflow"} sidebar`}
      className="workspace-sidebar"
      id="workspace-sidebar"
      style={{ "--sidebar-width": `${sidebarWidth}px` } as CSSProperties}
    >
      {activityId === "sessions" ? <SessionsView /> : <WorkflowView />}
      <SidebarResizeHandle />
    </aside>
  );
}
