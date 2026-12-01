import { useQuery } from "@tanstack/react-query";
import { getHealth } from "./client";
import { queryKeys } from "./queryKeys";

export function useBackendStatus() {
  return useQuery({
    queryKey: queryKeys.systemHealth,
    queryFn: getHealth,
    retry: false,
    staleTime: 10_000,
  });
}
