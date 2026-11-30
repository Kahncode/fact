import { useQuery } from "@tanstack/react-query";

import { projectsQuery } from "@/api/queries";
import { DataTable } from "@/components/data-table";
import { runColumns } from "@/components/runs/run-columns";
import { RunsFilters } from "@/components/runs/runs-filters";
import { useRuns, useWorkflowNames } from "@/components/runs/use-runs";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import type { RunsSearch } from "@/lib/runs-search";
import { useNow } from "@/lib/use-now";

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
 * paging, for one project or, without `project`, across projects; a column's header sorts the page shown. The caller
 * keeps `search` (the URL).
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
  const workflows = useWorkflowNames(project);
  const now = useNow();
  const { page = 1, ...filters } = search;
  return (
    <div className="flex flex-col gap-4">
      <RunsFilters filters={filters} workflows={workflows} onChange={onSearchChange} />
      {runs.isPending && <Loading label="Loading runs…" />}
      {runs.isError && (
        <ErrorState message="Could not load the runs." onRetry={() => void runs.refetch()} />
      )}
      {runs.data?.rows.length === 0 && <Empty title="No runs match" />}
      {runs.data && runs.data.rows.length > 0 && (
        <DataTable
          label="Runs"
          columns={runColumns({
            projectOf: (run) => project ?? names.get(run.project_id),
            across: !project,
            now,
          })}
          rows={runs.data.rows}
          rowKey={(run) => run.id}
          rowProps={(run) => ({ "data-run": run.id })}
          linked
          rowKeys="Runs"
          minWidth="min-w-[62rem]"
        />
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
