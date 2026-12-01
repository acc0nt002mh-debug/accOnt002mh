import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TopBar } from "./TopBar";

describe("TopBar", () => {
  it("shows only the X-AgenticDB application name", () => {
    render(<TopBar />);

    expect(screen.getByRole("banner")).toHaveTextContent("X-AgenticDB");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByText(/settings|session|activity/i)).not.toBeInTheDocument();
  });
});
