import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import { DataTable } from "@/components/data-table";
import { DrillLink } from "@/components/insights/drill-link";
import { runColumns } from "@/components/runs/run-columns";
import { useRunsPreview } from "@/components/runs/use-runs";
import { Section } from "@/components/ui/heading";
import { drillSearch, type DrillScope } from "@/lib/drill";

// The stage panel's Failed runs (docs/spec/11-ui-and-notifications.md, Insights navigation, drill-down and numbers):
// the 5 newest runs that failed at the stage within the window and version, read from the Runs list, in the Runs
// page's table without its Workflow, Duration and PRs columns (the panel is narrow and every row is of this workflow);
// a row opens its run, and the heading's "View all N in Runs" opens them all. Nothing when none failed there.

const SHOWN = 5;
const COLUMNS = new Set(["status", "task", "started", "cost"]);

export function FailedRuns({
  stage,
  scope,
  now,
}: {
  stage: Schemas["StageInsight"];
  scope: DrillScope;
  now: Date;
}) {
  const drill = { ...scope, filter: { failed_stage: stage.stage_id } };
  const failed = stage.failed_runs > 0;
  const runs = useRunsPreview(drillSearch(drill), scope.project, SHOWN, failed);
  if (!failed || !runs.data || runs.data.rows.length === 0) return null;
  const total = runs.data.total ?? stage.failed_runs;
  const id = `failed-runs-${stage.stage_id}`;
  return (
    <Section
      id={id}
      title="Failed runs"
      count={<CompactNumber value={total} />}
      level="subsection"
      className="gap-2"
      actions={
        <DrillLink
          {...drill}
          className="rounded-xs text-sm text-sage-ink focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          View all <CompactNumber value={total} /> in Runs
        </DrillLink>
      }
    >
      <DataTable
        label="Failed runs"
        columns={runColumns({ project: scope.project, now }).filter((column) =>
          COLUMNS.has(column.id),
        )}
        rows={runs.data.rows}
        rowKey={(run) => run.id}
        linked
      />
    </Section>
  );
}
