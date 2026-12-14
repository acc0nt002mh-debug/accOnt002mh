import { QueryObserver, focusManager, onlineManager } from "@tanstack/react-query";
import { waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiHttpError, ApiNetworkError } from "../api/errors";
import { createAppQueryClient, shouldRetryQuery } from "./queryClient";

describe("application query synchronization defaults", () => {
  it("revalidates stale queries after focus and network reconnection and pauses polling in hidden tabs", () => {
    const queries = createAppQueryClient().getDefaultOptions().queries;
    expect(queries?.refetchOnWindowFocus).toBe(true);
    expect(queries?.refetchOnReconnect).toBe(true);
    expect(queries?.refetchIntervalInBackground).toBe(false);
  });

  it("retries transient backend failures with a bounded exponential delay, but not client errors", () => {
    expect(shouldRetryQuery(0, new ApiNetworkError(new Error("offline")))).toBe(true);
    expect(shouldRetryQuery(1, new ApiHttpError(503, "Unavailable"))).toBe(true);
    expect(shouldRetryQuery(0, new ApiHttpError(404, "Not Found"))).toBe(false);
    expect(shouldRetryQuery(2, new ApiNetworkError(new Error("offline")))).toBe(false);

    const retryDelay = createAppQueryClient().getDefaultOptions().queries?.retryDelay;
    expect(typeof retryDelay).toBe("function");
    if (typeof retryDelay === "function") {
      expect(retryDelay(0, new Error())).toBe(750);
      expect(retryDelay(1, new Error())).toBe(1500);
      expect(retryDelay(8, new Error())).toBe(5000);
    }
  });

  it("automatically revalidates an active stale query on focus and reconnection", async () => {
    const previousFocus = focusManager.isFocused();
    const previousOnline = onlineManager.isOnline();
    const client = createAppQueryClient();
    const queryFn = vi.fn(async () => "fresh");
    const observer = new QueryObserver(client, { queryKey: ["focus-sync"], queryFn, staleTime: 0 });
    const unsubscribe = observer.subscribe(() => undefined);
    client.mount();

    await waitFor(() => expect(queryFn).toHaveBeenCalledTimes(1));
    focusManager.setFocused(false);
    focusManager.setFocused(true);
    await waitFor(() => expect(queryFn).toHaveBeenCalledTimes(2));
    onlineManager.setOnline(false);
    onlineManager.setOnline(true);
    await waitFor(() => expect(queryFn).toHaveBeenCalledTimes(3));

    unsubscribe();
    client.unmount();
    focusManager.setFocused(previousFocus);
    onlineManager.setOnline(previousOnline);
  });
});
