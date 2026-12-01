import { useQuery } from "@tanstack/react-query";
import { getSystemInfo } from "./client";
import { queryKeys } from "./queryKeys";

export function useSystemInfo(enabled = true) {
  return useQuery({
    queryKey: queryKeys.systemInfo,
    queryFn: getSystemInfo,
    enabled,
    retry: false,
    staleTime: 30_000,
  });
}
