import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ActivityBar } from "./ActivityBar";
import { ShellLayoutProvider } from "./ShellLayoutProvider";

describe("ActivityBar", () => {
  it("offers Projects and Workflow and disables Workflow without an active Project", () => {
    render(
      <ShellLayoutProvider>
        <ActivityBar hasActiveProject={false} />
      </ShellLayoutProvider>,
    );

    expect(screen.getByRole("navigation", { name: "Workspace activities" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Projects" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Workflow" })).toBeDisabled();
  });

  it("switches panels and collapses when the selected activity is pressed again", () => {
    render(
      <ShellLayoutProvider>
        <ActivityBar hasActiveProject />
      </ShellLayoutProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Workflow" }));
    expect(screen.getByRole("button", { name: "Workflow" })).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(screen.getByRole("button", { name: "Workflow" }));
    expect(screen.getByRole("button", { name: "Workflow" })).toHaveAttribute("aria-expanded", "false");
  });
});
