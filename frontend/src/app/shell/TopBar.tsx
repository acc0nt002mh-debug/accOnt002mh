import { useProject } from "../../features/projects/hooks";
import { useActiveSessionId } from "./useActiveSessionId";
import { SessionSwitcher } from "./SessionSwitcher";

export function TopBar() {
  const activeSessionId = useActiveSessionId();
  const project = useProject(activeSessionId);

  return (
    <header className="topbar">
      <span className="topbar__brand">X-AgenticDB</span>
      <div className="topbar__session">
        {project.data ? <SessionSwitcher project={project.data} /> : null}
      </div>
    </header>
  );
}
