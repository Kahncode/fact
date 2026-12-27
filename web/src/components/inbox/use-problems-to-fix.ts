import { useQuery } from "@tanstack/react-query";

import { problemsToFixQuery } from "@/api/queries";
import type { ProblemRow } from "@/components/inbox/model";

export interface ProblemsToFix {
  problems: readonly ProblemRow[];
  isPending: boolean;
  error: Error | null;
  retry: () => void;
}

/**
 * The projects with a problem to fix, for Home's Inbox. A project's own (`project`) has none, whatever Home left in the
 * cache: its problems are in its banner.
 */
export function useProblemsToFix(project: string | undefined): ProblemsToFix {
  const home = project === undefined;
  const read = useQuery({ ...problemsToFixQuery, enabled: home });
  return {
    problems: home ? (read.data ?? []) : [],
    isPending: home && read.isPending,
    error: home ? read.error : null,
    retry: () => void read.refetch(),
  };
}
