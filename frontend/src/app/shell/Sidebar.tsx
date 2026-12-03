import type { CSSProperties } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import type { ProjectOut } from "../../api/contracts";
import { useShellLayout } from "./useShellLayout";
import { SidebarResizeHandle } from "./SidebarResizeHandle";
import { SessionsView } from "./views/SessionsView";
import { WorkflowView } from "./views/WorkflowView";

export function Sidebar({ projectQuery }: { projectQuery: UseQueryResult<ProjectOut, Error> }) {
  const { activityId, sidebarCollapsed, sidebarWidth, activateActivity } = useShellLayout();

  if (sidebarCollapsed) return null;

  return (
    <aside
      aria-label={`${activityId === "sessions" ? "Sessions" : "Workflow"} sidebar`}
      className="workspace-sidebar"
      id="workspace-sidebar"
      style={{ "--sidebar-width": `${sidebarWidth}px` } as CSSProperties}
    >
      <header className="sidebar-header">
        <h2 id="sidebar-view-title">{activityId === "sessions" ? "Sessions" : "Workflow"}</h2>
        <button
          aria-label="Close sidebar"
          className="icon-button sidebar-close-button"
          onClick={() => activateActivity(activityId)}
          title="Close sidebar"
          type="button"
        >
          <svg aria-hidden="true" focusable="false" viewBox="0 0 20 20">
            <path d="m13 4-7 6 7 6" />
            <path d="M18 3v14" />
          </svg>
        </button>
      </header>
      {activityId === "sessions" ? <SessionsView /> : <WorkflowView projectQuery={projectQuery} />}
      <SidebarResizeHandle />
    </aside>
  );
}
