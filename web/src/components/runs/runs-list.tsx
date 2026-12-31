import { Navigate } from "@tanstack/react-router";

import { DataTable } from "@/components/data-table";
import { FromInsights } from "@/components/runs/from-insights";
import { runColumns } from "@/components/runs/run-columns";
import { NarrowRunsFilters, RunsFilters } from "@/components/runs/runs-filters";
import { useRuns, useSearchWithoutLacked, useWorkflowNames } from "@/components/runs/use-runs";
import { Empty, ErrorState, Loading, NoMatch } from "@/components/states";
import { Button } from "@/components/ui/button";
import { insightsChips } from "@/lib/insights-chips";
import { useNarrow } from "@/lib/narrow";
import { PAGE_SIZE, type RunsSearch } from "@/lib/runs-search";
import { useNow } from "@/lib/use-now";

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
        variant="secondary"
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
        variant="secondary"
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

/** "Showing 1–50 of 123 runs": the rows of this page among every run the filters match. */
function Showing({ page, rows, total }: { page: number; rows: number; total: number }) {
  const first = (page - 1) * PAGE_SIZE + 1;
  return (
    <p className="text-sm text-muted-foreground">
      Showing {first}–{first + rows - 1} of <b className="font-mono text-ink">{total}</b>{" "}
      {total === 1 ? "run" : "runs"}
    </p>
  );
}

/**
 * The Runs page's body (docs/spec/ui-runs.md, Runs: Runs): filters, the filters an Insights
 * link set as removable chips, the total, one row per run and paging, for one project; a column's header sorts the
 * page shown. The caller keeps `search` (the URL).
 */
export function RunsList({
  project,
  search,
  onSearchChange,
}: {
  project: string;
  search: RunsSearch;
  onSearchChange: (search: RunsSearch) => void;
}) {
  const runs = useRuns(search, project);
  const workflows = useWorkflowNames(project);
  const carried = useSearchWithoutLacked(project, search);
  const now = useNow();
  const narrow = useNarrow();
  const { page = 1, ...filters } = search;
  // the narrow layout's sheet sets the order too: alone, it did not come from Insights
  const fromInsights = insightsChips(filters).some(
    (chip) => !["workflow", "sort"].includes(chip.key),
  );
  if (carried) {
    return <Navigate to="/projects/$project/runs" params={{ project }} search={carried} replace />;
  }
  return (
    <div className="flex flex-col gap-4">
      {narrow ? (
        <NarrowRunsFilters
          filters={filters}
          workflows={workflows}
          onChange={onSearchChange}
          fromInsights={fromInsights}
        />
      ) : (
        <RunsFilters filters={filters} workflows={workflows} onChange={onSearchChange} />
      )}
      {(!narrow || fromInsights) && (
        <FromInsights search={filters} onSearchChange={onSearchChange} />
      )}
      {runs.isPending && <Loading label="Loading the runs…" />}
      {runs.isError && (
        <ErrorState
          message="Could not load the runs"
          error={runs.error}
          onRetry={() => void runs.refetch()}
        />
      )}
      {runs.data?.rows.length === 0 &&
        (Object.keys(filters).length > 0 ? (
          <NoMatch
            title="No runs match these filters."
            onClear={() => {
              onSearchChange({});
            }}
          />
        ) : (
          <Empty title="No runs yet" sketch="boat" size="page">
            Smooth sailing.
          </Empty>
        ))}
      {runs.data && runs.data.rows.length > 0 && runs.data.total !== null && (
        <Showing page={page} rows={runs.data.rows.length} total={runs.data.total} />
      )}
      {runs.data && runs.data.rows.length > 0 && (
        <DataTable
          label="Runs"
          columns={runColumns({ project, now, list: true })}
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
