import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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
  it("shows concise source state and keeps technical metadata available on demand", async () => {
    render(<SourceTable sources={[source]} />);

    expect(screen.getByRole("row", { name: /sales\.csv/ })).toBeInTheDocument();
    expect(screen.getByText("2.0 KB")).toBeInTheDocument();
    expect(screen.getByText("CSV")).toBeInTheDocument();
    expect(screen.getByText("Not checked")).toBeInTheDocument();
    expect(screen.queryByText("unverified")).not.toBeInTheDocument();
    const trigger = screen.getByRole("button", { name: "Source details" });
    await userEvent.setup().click(trigger);
    const dialog = screen.getByRole("dialog", { name: "Source details" });
    expect(screen.getByText("a".repeat(64))).toBeInTheDocument();
    expect(dialog).toContainElement(screen.getByText("a".repeat(64)));
    expect(screen.getAllByRole("row", { name: /sales\.csv/ })).toHaveLength(1);
    await userEvent.setup().click(screen.getByRole("button", { name: "Close Source details" }));
    expect(screen.queryByRole("dialog", { name: "Source details" })).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("shows duplicate content clearly", () => {
    render(
      <SourceTable
        sources={[{ ...source, duplicate_of: "01ARZ3NDEKTSV4RRFFQ69G5FAY" }]}
      />,
    );

    expect(screen.getByText("Duplicate content of another Source in this Project")).toBeInTheDocument();
  });

  it("shows pending metadata for a receiving intake attempt", async () => {
    render(
      <SourceTable
        sources={[{ ...source, status: "receiving", size_bytes: null, sha256: null }]}
      />,
    );

    expect(screen.getByText("Pending")).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Source details" }));
    expect(screen.getByText("Not available")).toBeInTheDocument();
  });

  it("shows unavailable size for a terminal failed intake attempt", () => {
    render(
      <SourceTable
        sources={[{ ...source, status: "failed", size_bytes: null, sha256: null }]}
      />,
    );

    expect(screen.getByRole("row", { name: /sales\.csv/ })).toBeInTheDocument();
    expect(screen.getByText("Unavailable")).toBeInTheDocument();
    expect(screen.getByText("failed")).toBeInTheDocument();
  });

  it("keeps long filenames and less common formats readable without exposing internal IDs", () => {
    const longName = `${"sensor-export-".repeat(18)}.ndjson`;
    const second = {
      ...source,
      id: "01ARZ3NDEKTSV4RRFFQ69G5FAY",
      original_name: longName,
      detected_format: "ndjson" as const,
      duplicate_of: "01ARZ3NDEKTSV4RRFFQ69G5FAZ",
    };
    render(<SourceTable sources={[source, second]} />);

    expect(screen.getByRole("row", { name: new RegExp(longName) })).toBeInTheDocument();
    expect(screen.getByText("NDJSON")).toBeInTheDocument();
    expect(screen.getByText("Duplicate content of another Source in this Project")).toBeInTheDocument();
    expect(screen.queryByText(second.id)).not.toBeInTheDocument();
    expect(screen.queryByText(second.duplicate_of)).not.toBeInTheDocument();
    expect(document.querySelector(".source-table__container")).toBeInTheDocument();
  });
});
