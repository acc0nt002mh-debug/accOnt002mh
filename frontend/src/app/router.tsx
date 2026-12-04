import { createBrowserRouter, type RouteObject } from "react-router";
import { EmptyState } from "../components/EmptyState";
import { HomePage } from "../features/home/HomePage";
import { SessionOverviewPage } from "../features/projects/SessionOverviewPage";
import { SystemStatusPage } from "../features/system/SystemStatusPage";
import { SourcesPage } from "../features/sources/SourcesPage";
import { AppShell } from "./shell/AppShell";

export const appRoutes: RouteObject[] = [
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <HomePage /> },
      { path: "p/:pid", element: <SessionOverviewPage /> },
      { path: "p/:pid/sources", element: <SourcesPage /> },
      { path: "system", element: <SystemStatusPage /> },
      {
        path: "*",
        element: <EmptyState title="Page not found" description="The requested page does not exist." />,
      },
    ],
  },
];

export const appRouter = createBrowserRouter(appRoutes);
