import { useParams } from "react-router";

export function useActiveSessionId(): string | undefined {
  return useParams().pid;
}
