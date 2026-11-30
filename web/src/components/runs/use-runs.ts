import { keepPreviousData, useQueries, useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";
import { projectsQuery, projectWorkflowsQuery } from "@/api/queries";
import { PAGE_SIZE, runsQuery, type RunsSearch } from "@/lib/runs-search";

/** One page of the Runs page's runs, and whether another follows (the query asks one row more than a page). */
async function fetchPage(search: RunsSearch, project: string | undefined) {
  const { data, error } = await api.GET("/api/v1/runs", {
    params: { query: runsQuery(search, project) },
  });
  if (error) {
    throw new Error("could not load the runs", { cause: error });
  }
  return { rows: data.slice(0, PAGE_SIZE), more: data.length > PAGE_SIZE };
}

/** One page of runs, in progress first; the key starts with `runs`, so the stream's run and step hints refetch it. */
export function useRuns(search: RunsSearch, project: string | undefined) {
  return useQuery({
    queryKey: ["runs", "list", { ...search, project }],
    queryFn: () => fetchPage(search, project),
    placeholderData: keepPreviousData,
  });
}

/** The workflow names of the project, or of every project; sorted, without repeats. */
export function useWorkflowNames(project: string | undefined): string[] {
  const projects = useQuery({ ...projectsQuery, enabled: !project });
  const names = project ? [project] : (projects.data ?? []).map((known) => known.name);
  const workflows = useQueries({ queries: names.map((name) => projectWorkflowsQuery(name)) });
  const found = new Set(
    workflows.flatMap((result) => (result.data?.workflows ?? []).map((workflow) => workflow.name)),
  );
  return [...found].sort();
}
