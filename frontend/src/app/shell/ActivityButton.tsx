import type { ActivityDefinition } from "./activityRegistry";

interface ActivityButtonProps {
  activity: ActivityDefinition;
  disabled: boolean;
  expanded: boolean;
  selected: boolean;
  onClick: () => void;
}

function ActivityGlyph({ icon }: { icon: ActivityDefinition["icon"] }) {
  return icon === "projects" ? (
    <svg aria-hidden="true" viewBox="0 0 20 20" focusable="false">
      <path d="M2.5 6.5h6l1.5 2h7.5v8.5h-15z" />
      <path d="M2.5 6.5V4.8c0-.7.6-1.3 1.3-1.3h4.1l1.6 2h6.7c.7 0 1.3.6 1.3 1.3v1.7" />
    </svg>
  ) : (
    <svg aria-hidden="true" viewBox="0 0 20 20" focusable="false">
      <circle cx="4" cy="10" r="2" />
      <circle cx="15.5" cy="4" r="2" />
      <circle cx="15.5" cy="16" r="2" />
      <path d="M6 9 13.5 5M6 11l7.5 4" />
    </svg>
  );
}

export function ActivityButton({
  activity,
  disabled,
  expanded,
  selected,
  onClick,
}: ActivityButtonProps) {
  return (
    <button
      aria-controls={expanded ? "workspace-sidebar" : undefined}
      aria-expanded={expanded}
      aria-label={activity.label}
      aria-pressed={selected}
      className="activity-button"
      disabled={disabled}
      onClick={onClick}
      title={activity.label}
      type="button"
    >
      <ActivityGlyph icon={activity.icon} />
      <span className="activity-button__label">{activity.label}</span>
    </button>
  );
}
