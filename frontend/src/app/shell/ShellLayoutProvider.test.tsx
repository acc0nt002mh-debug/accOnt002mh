import { useShellLayout } from "./useShellLayout";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { SHELL_LAYOUT_STORAGE_KEY, ShellLayoutProvider } from "./ShellLayoutProvider";

function LayoutProbe() {
  const { sidebarWidth, sidebarCollapsed, activityId, setSidebarWidth, activateActivity } =
    useShellLayout();
  return (
    <section>
      <output aria-label="Sidebar width">{sidebarWidth}</output>
      <output aria-label="Sidebar state">{sidebarCollapsed ? "collapsed" : "expanded"}</output>
      <output aria-label="Selected activity">{activityId}</output>
      <button onClick={() => setSidebarWidth(999)} type="button">
        Set oversized width
      </button>
      <button onClick={() => activateActivity("sessions")} type="button">
        Toggle Sessions
      </button>
      <button onClick={() => activateActivity("workflow")} type="button">
        Select Workflow
      </button>
    </section>
  );
}

function renderProvider() {
  return render(
    <ShellLayoutProvider>
      <LayoutProbe />
    </ShellLayoutProvider>,
  );
}

describe("ShellLayoutProvider", () => {
  beforeEach(() => window.localStorage.clear());

  it("uses documented defaults and clamps persisted width", () => {
    window.localStorage.setItem(
      SHELL_LAYOUT_STORAGE_KEY,
      JSON.stringify({ sidebarWidth: 999, sidebarCollapsed: false, activityId: "sessions" }),
    );
    renderProvider();

    expect(screen.getByLabelText("Sidebar width")).toHaveTextContent("450");
    expect(screen.getByLabelText("Selected activity")).toHaveTextContent("sessions");
  });

  it("falls back to defaults for corrupt local storage and persists only layout preferences", () => {
    window.localStorage.setItem(SHELL_LAYOUT_STORAGE_KEY, "{");
    renderProvider();

    expect(screen.getByLabelText("Sidebar width")).toHaveTextContent("280");
    expect(screen.getByLabelText("Sidebar state")).toHaveTextContent("expanded");
    expect(JSON.parse(window.localStorage.getItem(SHELL_LAYOUT_STORAGE_KEY) ?? "{}")).toEqual({
      sidebarWidth: 280,
      sidebarCollapsed: false,
      activityId: "sessions",
    });
  });

  it("toggles the selected activity and expands a newly selected panel", () => {
    renderProvider();
    fireEvent.click(screen.getByRole("button", { name: "Toggle Sessions" }));
    expect(screen.getByLabelText("Sidebar state")).toHaveTextContent("collapsed");

    fireEvent.click(screen.getByRole("button", { name: "Select Workflow" }));
    expect(screen.getByLabelText("Sidebar state")).toHaveTextContent("expanded");
    expect(screen.getByLabelText("Selected activity")).toHaveTextContent("workflow");
  });

  it("persists resized and collapsed layout preferences without a Project ID", () => {
    renderProvider();
    fireEvent.click(screen.getByRole("button", { name: "Set oversized width" }));
    fireEvent.click(screen.getByRole("button", { name: "Toggle Sessions" }));

    expect(JSON.parse(window.localStorage.getItem(SHELL_LAYOUT_STORAGE_KEY) ?? "{}")).toEqual({
      sidebarWidth: 450,
      sidebarCollapsed: true,
      activityId: "sessions",
    });

    fireEvent.click(screen.getByRole("button", { name: "Select Workflow" }));
    expect(JSON.parse(window.localStorage.getItem(SHELL_LAYOUT_STORAGE_KEY) ?? "{}")).toEqual({
      sidebarWidth: 450,
      sidebarCollapsed: false,
      activityId: "workflow",
    });
  });
});
