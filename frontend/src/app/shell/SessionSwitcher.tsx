import { useCallback, useState } from "react";
import type { ProjectOut } from "../../api/contracts";
import { SessionManagementModal } from "./SessionManagementModal";

export function SessionSwitcher({ project }: { project?: ProjectOut }) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);

  return (
    <>
      <button
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={project ? `Current Project: ${project.name}` : "Select Project"}
        className="project-switcher"
        onClick={() => setOpen(true)}
        type="button"
      >
        <span className="project-switcher__name">{project?.name ?? "Select Project"}</span>
        <span aria-hidden="true" className="project-switcher__chevron">▾</span>
      </button>
      {open ? <SessionManagementModal activeProject={project} onClose={close} /> : null}
    </>
  );
}
