import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ShellLayoutProvider } from "./ShellLayoutProvider";
import { SidebarResizeHandle } from "./SidebarResizeHandle";

function renderHandle() {
  return render(
    <ShellLayoutProvider>
      <SidebarResizeHandle />
    </ShellLayoutProvider>,
  );
}

describe("SidebarResizeHandle", () => {
  it("exposes a vertical separator and supports the documented keyboard steps", () => {
    renderHandle();
    const separator = screen.getByRole("separator", { name: "Resize sidebar" });

    expect(separator).toHaveAttribute("aria-orientation", "vertical");
    expect(separator).toHaveAttribute("aria-valuemin", "240");
    expect(separator).toHaveAttribute("aria-valuemax", "450");
    expect(separator).toHaveAttribute("aria-valuenow", "280");

    fireEvent.keyDown(separator, { key: "ArrowRight" });
    expect(separator).toHaveAttribute("aria-valuenow", "296");
    expect(separator).toHaveAttribute("aria-valuetext", "296 pixels");

    fireEvent.keyDown(separator, { key: "ArrowRight", shiftKey: true });
    expect(separator).toHaveAttribute("aria-valuenow", "360");
    fireEvent.keyDown(separator, { key: "ArrowLeft" });
    expect(separator).toHaveAttribute("aria-valuenow", "344");
    fireEvent.keyDown(separator, { key: "ArrowLeft", shiftKey: true });
    expect(separator).toHaveAttribute("aria-valuenow", "280");

    fireEvent.keyDown(separator, { key: "Home" });
    expect(separator).toHaveAttribute("aria-valuenow", "240");
    fireEvent.keyDown(separator, { key: "ArrowLeft" });
    expect(separator).toHaveAttribute("aria-valuenow", "240");

    fireEvent.keyDown(separator, { key: "End" });
    expect(separator).toHaveAttribute("aria-valuenow", "450");
    fireEvent.keyDown(separator, { key: "ArrowRight", shiftKey: true });
    expect(separator).toHaveAttribute("aria-valuenow", "450");
  });

  it("resizes with pointer movement and clamps at the maximum", () => {
    renderHandle();
    const separator = screen.getByRole("separator", { name: "Resize sidebar" });
    fireEvent.pointerDown(separator, { button: 0, pointerId: 1, clientX: 100 });
    fireEvent.pointerMove(separator, { pointerId: 1, clientX: 500 });
    expect(separator).toHaveAttribute("aria-valuenow", "450");
    fireEvent.pointerUp(separator, { pointerId: 1, clientX: 500 });
  });
});
