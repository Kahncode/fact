import { useQuery } from "@tanstack/react-query";

import { projectPoolsQuery } from "@/api/pool-queries";

/** Whether a runner of the project's pools is connected: the onboarding runner step's tick, read once it is live. */
export function useRunnerConnected(project: string, live: boolean): boolean {
  const pools = useQuery({ ...projectPoolsQuery(project), enabled: live });
  return Boolean(pools.data?.some((each) => (each.connections ?? []).some((r) => r.connected)));
}
