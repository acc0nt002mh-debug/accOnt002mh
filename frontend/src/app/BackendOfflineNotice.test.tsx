import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { BackendOfflineNotice } from "./BackendOfflineNotice";

describe("BackendOfflineNotice", () => {
  it("explains the offline state and allows a retry", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(<BackendOfflineNotice onRetry={onRetry} />);

    expect(screen.getByRole("alert")).toHaveTextContent("The local backend could not be reached.");
    await user.click(screen.getByRole("button", { name: "Retry connection" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});
