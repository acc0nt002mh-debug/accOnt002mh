import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { QueryBoundary } from "./QueryBoundary";

function result<T>(overrides: Partial<UseQueryResult<T, Error>>): UseQueryResult<T, Error> {
  return {
    data: undefined,
    error: null,
    isError: false,
    isPending: true,
    isRefetchError: false,
    isStale: false,
    refetch: vi.fn(),
    ...overrides,
  } as unknown as UseQueryResult<T, Error>;
}

describe("QueryBoundary", () => {
  it("renders loading", () => {
    render(
      <QueryBoundary query={result<string[]>({ isPending: true })}>
        {(items) => <p>{items.join(",")}</p>}
      </QueryBoundary>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Loading...");
  });

  it("renders empty", () => {
    render(
      <QueryBoundary
        query={result<string[]>({ data: [], isPending: false })}
        isEmpty={(items) => items.length === 0}
        emptyTitle="No results"
      >
        {(items) => <p>{items.join(",")}</p>}
      </QueryBoundary>,
    );
    expect(screen.getByRole("heading", { name: "No results" })).toBeInTheDocument();
  });

  it("renders errors and retries", () => {
    const refetch = vi.fn();
    render(
      <QueryBoundary
        query={result<string[]>({
          data: undefined,
          error: new Error("Request failed."),
          isPending: false,
          isError: true,
          refetch,
        })}
      >
        {(items) => <p>{items.join(",")}</p>}
      </QueryBoundary>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Request failed.");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("keeps cached content visible without a stale notice when none is requested", () => {
    render(
      <QueryBoundary
        query={result<string[]>({
          data: ["cached value"],
          isPending: false,
          isSuccess: true,
          isStale: true,
        })}
      >
        {(items) => <p>{items[0]}</p>}
      </QueryBoundary>,
    );
    expect(screen.getByText("cached value")).toBeInTheDocument();
    expect(screen.queryByText(/out of date|Could not sync/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry sync" })).not.toBeInTheDocument();
  });

  it("identifies stale Workflow cache and offers a refresh", () => {
    const refetch = vi.fn();
    render(
      <QueryBoundary
        query={result<string[]>({
          data: ["saved workflow"],
          isPending: false,
          isSuccess: true,
          isStale: true,
          refetch,
        })}
        staleMessage="Showing saved Workflow information that may be out of date."
      >
        {(items) => <p>{items[0]}</p>}
      </QueryBoundary>,
    );

    expect(screen.getByText("saved workflow")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("may be out of date");
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("keeps saved content visible and shows only a transient updating indicator during refetch", () => {
    render(
      <QueryBoundary
        query={result<string[]>({
          data: ["cached value"],
          isPending: false,
          isSuccess: true,
          isFetching: true,
          isStale: true,
        })}
      >
        {(items) => <p>{items[0]}</p>}
      </QueryBoundary>,
    );

    expect(screen.getByText("cached value")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Updating…");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a retry action only after a background refresh actually fails", () => {
    const refetch = vi.fn();
    render(
      <QueryBoundary
        query={result<string[]>({
          data: ["cached value"],
          error: new Error("Connection lost"),
          isPending: false,
          isSuccess: false,
          isRefetchError: true,
          refetch,
        })}
      >
        {(items) => <p>{items[0]}</p>}
      </QueryBoundary>,
    );

    expect(screen.getByText("cached value")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Could not sync the latest information");
    fireEvent.click(screen.getByRole("button", { name: "Retry sync" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("preserves local form state and nested scroll position across a background refresh", () => {
    function LocalWork() {
      const [value, setValue] = useState("draft");
      return (
        <div data-testid="scroll-region" style={{ maxHeight: 80, overflow: "auto" }}>
          <input aria-label="Unsaved note" onChange={(event) => setValue(event.target.value)} value={value} />
          <div style={{ height: 300 }}>Scrollable details</div>
        </div>
      );
    }
    const query = result<string[]>({ data: ["saved"], isPending: false, isSuccess: true });
    const view = render(
      <QueryBoundary query={query}>
        {() => <LocalWork />}
      </QueryBoundary>,
    );
    fireEvent.change(screen.getByRole("textbox", { name: "Unsaved note" }), { target: { value: "keep this draft" } });
    const region = screen.getByTestId("scroll-region");
    region.scrollTop = 48;
    view.rerender(
      <QueryBoundary query={result<string[]>({ data: ["saved"], isPending: false, isFetching: true, isSuccess: true })}>
        {() => <LocalWork />}
      </QueryBoundary>,
    );

    expect(screen.getByRole("textbox", { name: "Unsaved note" })).toHaveValue("keep this draft");
    expect(screen.getByTestId("scroll-region").scrollTop).toBe(48);
  });

  it("renders successful content", () => {
    render(
      <QueryBoundary
        query={result<string[]>({
          data: ["current value"],
          isPending: false,
          isSuccess: true,
          isStale: false,
        })}
      >
        {(items) => <p>{items[0]}</p>}
      </QueryBoundary>,
    );
    expect(screen.getByText("current value")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
