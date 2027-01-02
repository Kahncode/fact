import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";
import { projectWorkflowsQuery } from "@/api/queries";
import { openRunsPoll, SAFETY_NET_MS } from "@/lib/refresh-times";
import { useSwitched } from "@/lib/switched";
import { PAGE_SIZE, runsQuery, type RunsSearch } from "@/lib/runs-search";
import { runsKey } from "@/api/runs-key";

/**
 * One page of the Runs page's runs, whether another follows (the query asks one row more than a page) and how many
 * match over every page (`X-Total-Count`; null without it). Through the project's own list, which a public project's
 * visitor may read too.
 */
async function fetchPage(search: RunsSearch, project: string, size = PAGE_SIZE) {
  const { data, error, response } = await api.GET("/api/v1/projects/{project}/runs", {
    params: { path: { project }, query: { ...runsQuery(search), limit: size + 1 } },
  });
  if (!response.ok || !data) throw refusal(error, response, "could not load the runs");
  const total = response.headers.get("X-Total-Count");
  return {
    rows: data.slice(0, size),
    more: data.length > size,
    total: total === null ? null : Number(total),
  };
}

/** One page of runs, in progress first; the key starts with `runs`, so the stream's run hints refetch it. */
export function useRuns(search: RunsSearch, project: string) {
  return useQuery({
    queryKey: runsKey("list", { ...search, project }),
    queryFn: () => fetchPage(search, project),
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => openRunsPoll(state.data?.rows ?? [], SAFETY_NET_MS),
  });
}

/**
 * The first `size` runs a search matches on the Runs page, and how many it matches in all: a preview of that page
 * (the stage panel's failed runs). Off while `enabled` is false.
 */
export function useRunsPreview(
  search: RunsSearch,
  project: string,
  size: number,
  enabled: boolean,
) {
  return useQuery({
    queryKey: runsKey("preview", { ...search, project, size }),
    queryFn: () => fetchPage(search, project, size),
    enabled,
  });
}

/** The project's workflow names, sorted. */
export function useWorkflowNames(project: string): string[] {
  const workflows = useQuery(projectWorkflowsQuery(project));
  return (workflows.data?.workflows ?? []).map((workflow) => workflow.name).sort();
}

/** The filters that count at a stage, which mean nothing once none of the workflows carried over is left. */
const STAGE_KEYS = [
  "stage",
  "attempts",
  "min_attempts",
  "max_attempts",
  "failed_stage",
] as const satisfies readonly (keyof RunsSearch)[];

/**
 * The search to take the page's place when a switch of project carried over workflows this project turns out not to
 * have: without them, and without the stage filters when none is left. None while there is nothing to drop, or to know.
 */
export function useSearchWithoutLacked(
  project: string,
  search: RunsSearch,
): RunsSearch | undefined {
  const switched = useSwitched(project);
  const { data, isSuccess } = useQuery(projectWorkflowsQuery(project));
  if (!switched || !isSuccess || !search.workflow) return undefined;
  const known = new Set(data.workflows.map((workflow) => workflow.name));
  const workflow = search.workflow.filter((name) => known.has(name));
  if (workflow.length === search.workflow.length) return undefined;
  if (workflow.length > 0) return { ...search, workflow };
  const dropped = new Set<string>(["workflow", ...STAGE_KEYS]);
  return Object.fromEntries(Object.entries(search).filter(([key]) => !dropped.has(key)));
}
