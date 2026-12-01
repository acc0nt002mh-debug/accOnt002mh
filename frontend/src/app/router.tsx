import { createBrowserRouter, Navigate, type RouteObject } from "react-router";
import { EmptyState } from "../components/EmptyState";
import { SystemStatusPage } from "../features/system/SystemStatusPage";
import { AppShell } from "./shell/AppShell";

export const appRoutes: RouteObject[] = [
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to="/system" replace /> },
      { path: "system", element: <SystemStatusPage /> },
      {
        path: "*",
        element: <EmptyState title="Page not found" description="The requested page does not exist." />,
      },
    ],
  },
];

export const appRouter = createBrowserRouter(appRoutes);
