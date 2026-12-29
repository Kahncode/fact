import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";
import { projectWorkflowsQuery } from "@/api/queries";
import { openRunsPoll, SAFETY_NET_MS } from "@/lib/refresh-times";
import { PAGE_SIZE, runsQuery, type RunsSearch } from "@/lib/runs-search";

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
    queryKey: ["runs", "list", { ...search, project }],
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
    queryKey: ["runs", "preview", { ...search, project, size }],
    queryFn: () => fetchPage(search, project, size),
    enabled,
  });
}

/** The project's workflow names, sorted. */
export function useWorkflowNames(project: string): string[] {
  const workflows = useQuery(projectWorkflowsQuery(project));
  return (workflows.data?.workflows ?? []).map((workflow) => workflow.name).sort();
}
