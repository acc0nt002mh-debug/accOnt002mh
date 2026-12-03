import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { EmptyState } from "./EmptyState";
import { ErrorPanel } from "./ErrorPanel";

describe("accessible region names", () => {
  it("keeps repeated error and empty regions linked to unique headings", () => {
    render(
      <>
        <ErrorPanel title="Project unavailable" message="Could not load the Project." />
        <ErrorPanel title="Sessions unavailable" message="Could not load sessions." />
        <EmptyState title="No Project selected" />
        <EmptyState title="No sessions" />
      </>,
    );

    const regions = [
      ...screen.getAllByRole("alert"),
      screen.getByRole("region", { name: "No Project selected" }),
      screen.getByRole("region", { name: "No sessions" }),
    ];
    const headingIds = regions.map((region) => region.getAttribute("aria-labelledby"));

    expect(new Set(headingIds).size).toBe(regions.length);
    expect(headingIds.every((id) => Boolean(id && document.getElementById(id)))).toBe(true);
  });
});
