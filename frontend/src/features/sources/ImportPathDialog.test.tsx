import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { AppProviders } from "../../app/providers";
import type { ImportRoot } from "../../api/contracts";
import { ImportPathDialog } from "./ImportPathDialog";

const roots: ImportRoot[] = [{ id: "samples", label: "Samples" }];

describe("ImportPathDialog", () => {
  it("uses the shared accessible dialog and restores focus when closed with Escape", async () => {
    const user = userEvent.setup();
    render(
      <AppProviders>
        <ImportPathDialog pid="01ARZ3NDEKTSV4RRFFQ69G5FAW" roots={roots} />
      </AppProviders>,
    );

    const trigger = screen.getByRole("button", { name: "Import from a configured folder" });
    await user.click(trigger);
    const dialog = screen.getByRole("dialog", { name: "Import from a configured folder" });
    expect(dialog).toHaveAccessibleDescription(/path relative to that folder/);
    expect(screen.getByLabelText("Relative file path")).toHaveFocus();
    await user.keyboard("{Escape}");

    expect(screen.queryByRole("dialog", { name: "Import from a configured folder" })).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});
