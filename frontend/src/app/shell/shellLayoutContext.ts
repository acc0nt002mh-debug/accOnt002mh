import { createContext } from "react";
import type { ActivityId } from "./activityRegistry";

export interface ShellLayoutState {
  sidebarWidth: number;
  sidebarCollapsed: boolean;
  activityId: ActivityId;
}

export interface ShellLayoutContextValue extends ShellLayoutState {
  activateActivity: (activityId: ActivityId) => void;
  setSidebarWidth: (width: number) => void;
}

export const ShellLayoutContext = createContext<ShellLayoutContextValue | null>(null);
