import { fireEvent, render, screen } from "@testing-library/react";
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

  it("shows cached content with a stale notice", () => {
    const refetch = vi.fn();
    render(
      <QueryBoundary
        query={result<string[]>({
          data: ["cached value"],
          isPending: false,
          isSuccess: true,
          isStale: true,
          refetch,
        })}
      >
        {(items) => <p>{items[0]}</p>}
      </QueryBoundary>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("out of date");
    expect(screen.getByText("cached value")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(refetch).toHaveBeenCalledOnce();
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
