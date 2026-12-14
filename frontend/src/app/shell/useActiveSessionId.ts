import { useParams } from "react-router";

export function useActiveProjectId(): string | undefined {
  return useParams().pid;
}
