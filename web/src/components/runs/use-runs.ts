import { keepPreviousData, useQueries, useQuery } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { projectsQuery, projectWorkflowsQuery } from "@/api/queries";
import { apiDate } from "@/lib/format";
import { PAGE_SIZE, runsQuery, type RunsSearch } from "@/lib/runs-search";

type Run = Schemas["RunRow"];
type Query = ReturnType<typeof runsQuery>;

// One page of the Runs page's runs. The API filters on one workflow type; several selected are one query each, for
// every row up to the end of the page, merged in the API's order.

/** The most rows one `GET /api/v1/runs` returns (`LIST_MAX` in `fact.api.run_rows`). */
const LIST_MAX = 200;

async function fetchRuns(query: Query): Promise<Run[]> {
  const { data, error } = await api.GET("/api/v1/runs", { params: { query } });
  if (error) {
    throw new Error("could not load the runs", { cause: error });
  }
  return data;
}

/** The first `count` rows the query matches, in pages of the most the API returns. */
async function fetchFirst(query: Query, count: number): Promise<Run[]> {
  const rows: Run[] = [];
  while (rows.length < count) {
    const limit = Math.min(LIST_MAX, count - rows.length);
    const page = await fetchRuns({ ...query, limit, offset: rows.length });
    rows.push(...page);
    if (page.length < limit) break;
  }
  return rows;
}

/** The API's order: active runs first, then the newest, then by id. */
function compareRuns(a: Run, b: Run): number {
  const finished = Number(a.status === "finished") - Number(b.status === "finished");
  if (finished !== 0) return finished;
  const newer = apiDate(b.created_at).getTime() - apiDate(a.created_at).getTime();
  if (newer !== 0) return newer;
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

async function fetchPage(search: RunsSearch, project: string | undefined) {
  const workflows = search.workflow ?? [];
  if (workflows.length < 2) {
    const rows = await fetchRuns(runsQuery(search, project));
    return { rows: rows.slice(0, PAGE_SIZE), more: rows.length > PAGE_SIZE };
  }
  const offset = ((search.page ?? 1) - 1) * PAGE_SIZE;
  const each = await Promise.all(
    workflows.map((workflow) =>
      fetchFirst(runsQuery({ ...search, workflow: [workflow] }, project), offset + PAGE_SIZE + 1),
    ),
  );
  const merged = each.flat().sort(compareRuns);
  return {
    rows: merged.slice(offset, offset + PAGE_SIZE),
    more: merged.length > offset + PAGE_SIZE,
  };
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
