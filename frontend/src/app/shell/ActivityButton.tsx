import type { ActivityDefinition } from "./activityRegistry";

interface ActivityButtonProps {
  activity: ActivityDefinition;
  disabled: boolean;
  expanded: boolean;
  selected: boolean;
  onClick: () => void;
}

function ActivityGlyph({ icon }: { icon: ActivityDefinition["icon"] }) {
  return icon === "sessions" ? (
    <svg aria-hidden="true" viewBox="0 0 20 20" focusable="false">
      <rect x="3" y="3" width="11" height="11" rx="1.5" />
      <path d="M6 16.5h10.5V6" />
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
