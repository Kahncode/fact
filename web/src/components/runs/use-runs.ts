import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";
import { projectWorkflowsQuery } from "@/api/queries";
import { PAGE_SIZE, runsQuery, type RunsSearch } from "@/lib/runs-search";

/**
 * One page of the Runs page's runs, whether another follows (the query asks one row more than a page) and how many
 * match over every page (`X-Total-Count`; null without it). Through the project's own list, which a public project's
 * visitor may read too.
 */
async function fetchPage(search: RunsSearch, project: string) {
  const { data, error, response } = await api.GET("/api/v1/projects/{project}/runs", {
    params: { path: { project }, query: runsQuery(search) },
  });
  if (error) {
    throw new Error("could not load the runs", { cause: error });
  }
  const total = response.headers.get("X-Total-Count");
  return {
    rows: data.slice(0, PAGE_SIZE),
    more: data.length > PAGE_SIZE,
    total: total === null ? null : Number(total),
  };
}

/** One page of runs, in progress first; the key starts with `runs`, so the stream's run hints refetch it. */
export function useRuns(search: RunsSearch, project: string) {
  return useQuery({
    queryKey: ["runs", "list", { ...search, project }],
    queryFn: () => fetchPage(search, project),
    placeholderData: keepPreviousData,
  });
}

/** The project's workflow names, sorted. */
export function useWorkflowNames(project: string): string[] {
  const workflows = useQuery(projectWorkflowsQuery(project));
  return (workflows.data?.workflows ?? []).map((workflow) => workflow.name).sort();
}
