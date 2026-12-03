import { describe, expect, it } from "vitest";
import { ARCHIVED_CURSOR_PARAM, getArchivedCursor, withArchivedCursor } from "./searchParams";

describe("Home URL state", () => {
  it("reads and updates the archived-list cursor while preserving other parameters", () => {
    const current = new URLSearchParams("tab=overview");
    const next = withArchivedCursor(current, "cursor-token");

    expect(getArchivedCursor(next)).toBe("cursor-token");
    expect(next.get("tab")).toBe("overview");
    expect(current.has(ARCHIVED_CURSOR_PARAM)).toBe(false);

    expect(getArchivedCursor(withArchivedCursor(next))).toBeUndefined();
    expect(withArchivedCursor(next).has(ARCHIVED_CURSOR_PARAM)).toBe(false);
  });
});
