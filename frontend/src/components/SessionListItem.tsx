import type { ReactNode } from "react";
import { Link } from "react-router";
import type { ProjectOut } from "../api/contracts";

interface SessionListItemProps {
  project: ProjectOut;
  isActive: boolean;
  onSelect?: () => void;
  children?: ReactNode;
}

export function SessionListItem({ project, isActive, onSelect, children }: SessionListItemProps) {
  return (
    <li className={`session-list-item${isActive ? " session-list-item--active" : ""}`}>
      <Link
        aria-current={isActive ? "page" : undefined}
        className="session-list-item__link"
        onClick={onSelect}
        to={`/p/${encodeURIComponent(project.id)}`}
      >
        <span className="session-list-item__name">{project.name}</span>
        {isActive ? <span aria-hidden="true" className="session-list-item__dot" /> : null}
      </Link>
      {children}
    </li>
  );
}
