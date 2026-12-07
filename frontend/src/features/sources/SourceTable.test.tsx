import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { SourceOut } from "../../api/contracts";
import { SourceTable } from "./SourceTable";

const source: SourceOut = {
  id: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
  project_id: "01ARZ3NDEKTSV4RRFFQ69G5FAW",
  original_name: "sales.csv",
  size_bytes: 2048,
  sha256: "a".repeat(64),
  detected_format: "csv",
  imported_via: "upload",
  status: "stored",
  integrity_status: "unverified",
  verified_at: null,
  duplicate_of: null,
  created_at: "2026-12-04T00:00:00Z",
};

describe("SourceTable", () => {
  it("shows source metadata and keeps the full hash available to assistive technology", () => {
    render(<SourceTable sources={[source]} />);

    expect(screen.getByRole("row", { name: /sales\.csv/ })).toBeInTheDocument();
    expect(screen.getByText("2.0 KB")).toBeInTheDocument();
    expect(screen.getByText("CSV")).toBeInTheDocument();
    expect(screen.getByText("unverified")).toBeInTheDocument();
    expect(screen.getByText("a".repeat(64))).toBeInTheDocument();
  });

  it("shows duplicate content and pending metadata clearly", () => {
    render(
      <SourceTable
        sources={[
          {
            ...source,
            size_bytes: null,
            sha256: null,
            duplicate_of: "01ARZ3NDEKTSV4RRFFQ69G5FAY",
          },
        ]}
      />,
    );

    expect(screen.getByText("Duplicate content of source 01ARZ3NDEKTSV4RRFFQ69G5FAY")).toBeInTheDocument();
    expect(screen.getByText("Pending")).toBeInTheDocument();
    expect(screen.getByText("Not available")).toBeInTheDocument();
  });
});
