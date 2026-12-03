import { useContext } from "react";
import { ShellLayoutContext } from "./shellLayoutContext";

export function useShellLayout() {
  const context = useContext(ShellLayoutContext);
  if (!context) {
    throw new Error("useShellLayout must be used inside ShellLayoutProvider.");
  }
  return context;
}
