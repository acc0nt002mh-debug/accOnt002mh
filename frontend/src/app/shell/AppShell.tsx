import { Outlet } from "react-router";
import { TopBar } from "./TopBar";

export function AppShell() {
  return (
    <div className="app-shell">
      <TopBar />
      <main className="app-shell__main" id="main-content">
        <Outlet />
      </main>
    </div>
  );
}
