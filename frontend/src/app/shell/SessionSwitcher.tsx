import { useCallback, useState } from "react";
import type { ProjectOut } from "../../api/contracts";
import { SessionManagementModal } from "./SessionManagementModal";

export function SessionSwitcher({ project }: { project: ProjectOut }) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);

  return (
    <>
      <button
        aria-haspopup="dialog"
        aria-expanded={open}
        className="session-switcher"
        onClick={() => setOpen(true)}
        type="button"
      >
        <span className="session-switcher__name">{project.name}</span>
        <span aria-hidden="true" className="session-switcher__chevron">▾</span>
      </button>
      {open ? <SessionManagementModal activeProject={project} onClose={close} /> : null}
    </>
  );
}
