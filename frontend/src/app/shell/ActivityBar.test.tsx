import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ActivityBar } from "./ActivityBar";
import { ShellLayoutProvider } from "./ShellLayoutProvider";

describe("ActivityBar", () => {
  it("offers Sessions and Workflow and disables Workflow without an active Project", () => {
    render(
      <ShellLayoutProvider>
        <ActivityBar hasActiveSession={false} />
      </ShellLayoutProvider>,
    );

    expect(screen.getByRole("navigation", { name: "Workspace activities" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sessions" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Workflow" })).toBeDisabled();
  });

  it("switches panels and collapses when the selected activity is pressed again", () => {
    render(
      <ShellLayoutProvider>
        <ActivityBar hasActiveSession />
      </ShellLayoutProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Workflow" }));
    expect(screen.getByRole("button", { name: "Workflow" })).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(screen.getByRole("button", { name: "Workflow" }));
    expect(screen.getByRole("button", { name: "Workflow" })).toHaveAttribute("aria-expanded", "false");
  });
});
