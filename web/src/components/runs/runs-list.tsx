import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api } from "@/api/client";
import { projectsQuery } from "@/api/queries";
import { RunRow } from "@/components/runs/run-row";
import { RunsFilters } from "@/components/runs/runs-filters";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { PAGE_SIZE, runsQuery, type RunsSearch } from "@/lib/runs-search";

const TICK_MS = 1_000; // the running runs' durations count up

const COLUMNS = [
  "Status",
  "Task",
  "Stage or outcome",
  "Started by",
  "Started",
  "Duration",
  "Cost",
  "PRs",
];

function useNow() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => {
      setNow(new Date());
    }, TICK_MS);
    return () => {
      clearInterval(timer);
    };
  }, []);
  return now;
}

/** One page of runs, in progress first; the key starts with `runs`, so the stream's run and step hints refetch it. */
function useRuns(search: RunsSearch, project: string | undefined) {
  const query = runsQuery(search, project);
  return useQuery({
    queryKey: ["runs", "list", query],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/runs", { params: { query } });
      if (error) {
        throw new Error("could not load the runs", { cause: error });
      }
      return { rows: data.slice(0, PAGE_SIZE), more: data.length > PAGE_SIZE };
    },
    placeholderData: keepPreviousData,
  });
}

/** Project names by id, for the runs across projects. */
function useProjectNames(enabled: boolean) {
  const projects = useQuery({ ...projectsQuery, enabled });
  return new Map(projects.data?.map((known) => [known.id, known.name]));
}

function Pager({
  page,
  more,
  onPage,
}: {
  page: number;
  more: boolean;
  onPage: (page: number) => void;
}) {
  if (page === 1 && !more) return null;
  return (
    <nav aria-label="Pages" className="flex items-center justify-end gap-3 text-sm">
      <Button
        variant="outline"
        size="sm"
        disabled={page === 1}
        onClick={() => {
          onPage(page - 1);
        }}
      >
        Newer
      </Button>
      <span className="font-mono">Page {page}</span>
      <Button
        variant="outline"
        size="sm"
        disabled={!more}
        onClick={() => {
          onPage(page + 1);
        }}
      >
        Older
      </Button>
    </nav>
  );
}

/**
 * The Runs page's body (docs/spec/11-ui-and-notifications.md, Pages, refined: Runs): filters, one row per run and
 * paging, for one project or, without `project`, across projects. The caller keeps `search` (the URL).
 */
export function RunsList({
  project,
  search,
  onSearchChange,
}: {
  project?: string | undefined;
  search: RunsSearch;
  onSearchChange: (search: RunsSearch) => void;
}) {
  const runs = useRuns(search, project);
  const names = useProjectNames(!project);
  const now = useNow();
  const { page = 1, ...filters } = search;
  return (
    <div className="flex flex-col gap-4">
      <RunsFilters filters={filters} onChange={onSearchChange} />
      {runs.isPending && <Loading label="Loading runs…" />}
      {runs.isError && (
        <ErrorState message="Could not load the runs." onRetry={() => void runs.refetch()} />
      )}
      {runs.data?.rows.length === 0 && <Empty title="No runs match" />}
      {runs.data && runs.data.rows.length > 0 && (
        <div className="overflow-x-auto rounded-md border bg-card">
          <table aria-label="Runs" className="w-full min-w-[56rem] text-left">
            <thead className="text-xs text-muted-foreground">
              <tr>
                {COLUMNS.map((column) => (
                  <th key={column} scope="col" className="px-3 py-2 font-medium">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {runs.data.rows.map((run) => (
                <RunRow
                  key={run.id}
                  run={run}
                  now={now}
                  project={project ? undefined : names.get(run.project_id)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {runs.data && (
        <Pager
          page={page}
          more={runs.data.more}
          onPage={(next) => {
            onSearchChange({ ...filters, page: next > 1 ? next : undefined });
          }}
        />
      )}
    </div>
  );
}
