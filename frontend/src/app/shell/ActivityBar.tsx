import { activities } from "./activityRegistry";
import { ActivityButton } from "./ActivityButton";
import { useShellLayout } from "./useShellLayout";

interface ActivityBarProps {
  hasActiveSession: boolean;
}

export function ActivityBar({ hasActiveSession }: ActivityBarProps) {
  const { activityId, sidebarCollapsed, activateActivity } = useShellLayout();

  return (
    <nav aria-label="Workspace activities" className="activity-bar">
      {activities.map((activity) => {
        const selected = activity.id === activityId;
        return (
          <ActivityButton
            key={activity.id}
            activity={activity}
            disabled={activity.requiresSession && !hasActiveSession}
            expanded={selected && !sidebarCollapsed}
            selected={selected}
            onClick={() => activateActivity(activity.id)}
          />
        );
      })}
    </nav>
  );
}
