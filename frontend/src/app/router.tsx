import { createBrowserRouter, type RouteObject } from "react-router";
import { EmptyState } from "../components/EmptyState";
import { HomePage } from "../features/home/HomePage";
import { ProjectOverviewPage } from "../features/projects/SessionOverviewPage";
import { SystemStatusPage } from "../features/system/SystemStatusPage";
import { SourcesPage } from "../features/sources/SourcesPage";
import { DatasetVersionPage } from "../features/datasets/DatasetVersionPage";
import { DatasetCatalogPage } from "../features/datasets/DatasetCatalogPage";
import { DatasetPage } from "../features/datasets/DatasetPage";
import { AppShell } from "./shell/AppShell";

export const appRoutes: RouteObject[] = [
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <HomePage /> },
      { path: "p/:pid", element: <ProjectOverviewPage /> },
      { path: "p/:pid/sources", element: <SourcesPage /> },
      { path: "p/:pid/datasets", element: <DatasetCatalogPage /> },
      { path: "p/:pid/datasets/:did", element: <DatasetPage /> },
      { path: "p/:pid/datasets/:did/versions/:vid", element: <DatasetVersionPage /> },
      { path: "system", element: <SystemStatusPage /> },
      {
        path: "*",
        element: <EmptyState title="Page not found" description="The requested page does not exist." />,
      },
    ],
  },
];

export const appRouter = createBrowserRouter(appRoutes);
