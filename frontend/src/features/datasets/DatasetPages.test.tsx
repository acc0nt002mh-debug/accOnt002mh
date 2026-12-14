import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { DatasetSummary, DatasetVersion } from "../../api/contracts";
import { AppProviders } from "../../app/providers";
import { createAppQueryClient } from "../../app/queryClient";
import { makeProjectResponse, PROJECT_ALPHA_ID } from "../../test/factories";
import { createMockFetch } from "../../test/mockFetch";
import { DatasetCatalogPage } from "./DatasetCatalogPage";
import { DatasetPage } from "./DatasetPage";

const DATASET_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
const VERSION_ONE_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAZ";
const VERSION_TWO_ID = "01ARZ3NDEKTSV4RRFFQ69G5FB0";

const dataset: DatasetSummary = {
  id: DATASET_ID,
  project_id: PROJECT_ALPHA_ID,
  name: "Telemetry",
  description: "Synthetic records",
  created_at: "2026-12-04T00:00:00Z",
  version_count: 2,
};

function version(id: string, versionNumber: number, sourceId: string): DatasetVersion {
  return {
    id,
    project_id: PROJECT_ALPHA_ID,
    dataset_id: DATASET_ID,
    source_id: sourceId,
    version_number: versionNumber,
    row_count: versionNumber * 10,
    column_count: 3,
    source_sha256: "a".repeat(64),
    raw_text_artifact_id: "01ARZ3NDEKTSV4RRFFQ69G5FB1",
    parquet_artifact_id: "01ARZ3NDEKTSV4RRFFQ69G5FB2",
    parquet_sha256: "b".repeat(64),
    parquet_size_bytes: 1024,
    schema: [],
    conversion_manifest: {},
    created_at: `2026-12-0${versionNumber}T00:00:00Z`,
  };
}

function renderAt(path: string, fetchRoutes: Parameters<typeof createMockFetch>[0]) {
  const fetchMock = createMockFetch(fetchRoutes);
  vi.stubGlobal("fetch", fetchMock);
  const router = createMemoryRouter(
    [
      { path: "/p/:pid/datasets", element: <DatasetCatalogPage /> },
      { path: "/p/:pid/datasets/:did", element: <DatasetPage /> },
    ],
    { initialEntries: [path] },
  );
  render(<AppProviders client={createAppQueryClient()}><RouterProvider router={router} /></AppProviders>);
  return { fetchMock, router };
}

describe("Project Dataset workflow", () => {
  it("lists Datasets, creates a named Dataset, and opens its scoped detail", async () => {
    const created = { ...dataset, id: "01ARZ3NDEKTSV4RRFFQ69G5FB3", name: "New telemetry", version_count: 0 };
    const { fetchMock } = renderAt(`/p/${PROJECT_ALPHA_ID}/datasets`, {
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}`]: { body: makeProjectResponse() },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/datasets`]: { body: [dataset] },
      [`POST /api/v1/projects/${PROJECT_ALPHA_ID}/datasets`]: { status: 201, body: created },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/datasets/${created.id}`]: { body: created },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/datasets/${created.id}/versions`]: { body: [] },
    });
    const user = userEvent.setup();

    expect(await screen.findByRole("heading", { name: "Datasets" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Telemetry" })).toHaveAttribute(
      "href", `/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_ID}`,
    );
    await user.type(screen.getByLabelText("Name"), "New telemetry");
    await user.type(screen.getByLabelText("Description (optional)"), "  local data  ");
    await user.click(screen.getByRole("button", { name: "Create Dataset" }));

    expect(await screen.findByRole("heading", { name: "New telemetry" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "No Versions yet" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/v1/projects/${PROJECT_ALPHA_ID}/datasets`,
      expect.objectContaining({ method: "POST", body: JSON.stringify({ name: "New telemetry", description: "local data" }) }),
    );
  });

  it("shows Dataset Version history newest first and links Sources to the explicit target", async () => {
    const latest = version(VERSION_TWO_ID, 2, "01ARZ3NDEKTSV4RRFFQ69G5FB4");
    const first = version(VERSION_ONE_ID, 1, "01ARZ3NDEKTSV4RRFFQ69G5FB5");
    renderAt(`/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_ID}`, {
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/datasets/${DATASET_ID}`]: { body: dataset },
      [`GET /api/v1/projects/${PROJECT_ALPHA_ID}/datasets/${DATASET_ID}/versions`]: { body: [latest, first] },
    });

    expect(await screen.findByRole("heading", { name: "Telemetry" })).toBeInTheDocument();
    const history = await screen.findByRole("table", { name: "Dataset Version history" });
    const rows = within(history).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("Version 2");
    expect(rows[2]).toHaveTextContent("Version 1");
    expect(within(rows[1]!).getByRole("link", { name: "Open Version" })).toHaveAttribute(
      "href", `/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_ID}/versions/${VERSION_TWO_ID}`,
    );
    expect(screen.getByRole("link", { name: "Create Version from a Source" })).toHaveAttribute(
      "href", `/p/${PROJECT_ALPHA_ID}/sources?datasetId=${DATASET_ID}`,
    );
  });
});
