import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it } from "vitest";
import { AppProviders } from "../providers";
import { TopBar } from "./TopBar";

describe("TopBar", () => {
  it("shows the application name without a session switcher on Home", () => {
    const router = createMemoryRouter([{ path: "/", element: <TopBar /> }]);
    render(
      <AppProviders>
        <RouterProvider router={router} />
      </AppProviders>,
    );

    expect(screen.getByRole("banner")).toHaveTextContent("X-AgenticDB");
    expect(screen.queryByRole("button", { name: /session/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /settings/i })).not.toBeInTheDocument();
  });
});
