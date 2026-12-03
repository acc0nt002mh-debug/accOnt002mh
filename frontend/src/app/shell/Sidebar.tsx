import type { CSSProperties } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import type { ProjectOut } from "../../api/contracts";
import { useShellLayout } from "./useShellLayout";
import { SidebarResizeHandle } from "./SidebarResizeHandle";
import { SessionsView } from "./views/SessionsView";
import { WorkflowView } from "./views/WorkflowView";

export function Sidebar({ projectQuery }: { projectQuery: UseQueryResult<ProjectOut, Error> }) {
  const { activityId, sidebarCollapsed, sidebarWidth } = useShellLayout();

  if (sidebarCollapsed) return null;

  return (
    <aside
      aria-label={`${activityId === "sessions" ? "Sessions" : "Workflow"} sidebar`}
      className="workspace-sidebar"
      id="workspace-sidebar"
      style={{ "--sidebar-width": `${sidebarWidth}px` } as CSSProperties}
    >
      {activityId === "sessions" ? <SessionsView /> : <WorkflowView projectQuery={projectQuery} />}
      <SidebarResizeHandle />
    </aside>
  );
}
