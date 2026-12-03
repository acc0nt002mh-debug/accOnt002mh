import { useCallback, useEffect, useMemo, useState, type PropsWithChildren } from "react";
import { isActivityId, type ActivityId } from "./activityRegistry";
import { ShellLayoutContext, type ShellLayoutState } from "./shellLayoutContext";

export const SHELL_LAYOUT_STORAGE_KEY = "xadb.ui.v1";
export const SIDEBAR_DEFAULT_WIDTH = 280;
export const SIDEBAR_MIN_WIDTH = 240;
export const SIDEBAR_MAX_WIDTH = 450;

const defaults: ShellLayoutState = {
  sidebarWidth: SIDEBAR_DEFAULT_WIDTH,
  sidebarCollapsed: false,
  activityId: "sessions",
};

function clampSidebarWidth(width: number): number {
  return Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, width));
}

function readInitialState(): ShellLayoutState {
  try {
    const raw = window.localStorage.getItem(SHELL_LAYOUT_STORAGE_KEY);
    if (!raw) return defaults;
    const value: unknown = JSON.parse(raw);
    if (typeof value !== "object" || value === null) return defaults;
    const parsed = value as Partial<ShellLayoutState>;
    return {
      sidebarWidth:
        typeof parsed.sidebarWidth === "number" && Number.isFinite(parsed.sidebarWidth)
          ? clampSidebarWidth(parsed.sidebarWidth)
          : defaults.sidebarWidth,
      sidebarCollapsed:
        typeof parsed.sidebarCollapsed === "boolean"
          ? parsed.sidebarCollapsed
          : defaults.sidebarCollapsed,
      activityId: isActivityId(parsed.activityId) ? parsed.activityId : defaults.activityId,
    };
  } catch {
    return defaults;
  }
}

export function ShellLayoutProvider({ children }: PropsWithChildren) {
  const [state, setState] = useState(readInitialState);

  useEffect(() => {
    try {
      window.localStorage.setItem(SHELL_LAYOUT_STORAGE_KEY, JSON.stringify(state));
    } catch {
      // Layout preferences are optional and remain usable when storage is unavailable.
    }
  }, [state]);

  const activateActivity = useCallback((activityId: ActivityId) => {
    setState((current) =>
      current.activityId === activityId
        ? { ...current, sidebarCollapsed: !current.sidebarCollapsed }
        : { ...current, activityId, sidebarCollapsed: false },
    );
  }, []);

  const setSidebarWidth = useCallback((width: number) => {
    setState((current) => ({ ...current, sidebarWidth: clampSidebarWidth(width) }));
  }, []);

  const value = useMemo(
    () => ({ ...state, activateActivity, setSidebarWidth }),
    [state, activateActivity, setSidebarWidth],
  );

  return <ShellLayoutContext.Provider value={value}>{children}</ShellLayoutContext.Provider>;
}
