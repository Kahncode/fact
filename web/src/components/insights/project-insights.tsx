import type { Schemas } from "@/api/client";
import { DayCharts } from "@/components/insights/day-charts";
import { StatTiles, type Tile } from "@/components/insights/stat-tiles";
import { TokensSection } from "@/components/insights/tokens";
import { TrendCharts } from "@/components/insights/trend-charts";
import { CompactNumber } from "@/components/compact-number";
import { drillTo, type DrillScope } from "@/lib/drill";
import { formatShare } from "@/lib/insights";

type ProjectInsights = Schemas["ProjectInsights"];

// The project overview (docs/spec/11-ui-and-notifications.md, Insights): the headline numbers across the row, then PRs
// merged per day and runs per day by outcome, then cost per day and human actions per day, then the tokens per harness
// and model. Per-stage numbers are a workflow's (`WorkflowInsightsView`).

function tiles(insights: Schemas["Insights"], scope: DrillScope | undefined): Tile[] {
  const unknown = insights.cost_unknown_steps;
  return [
    {
      label: "Runs",
      value: <CompactNumber value={insights.runs} />,
      drill: drillTo(scope, {}),
    },
    { label: "Tasks done", value: <CompactNumber value={insights.tasks_done} /> },
    {
      label: "Total cost",
      value: <CompactNumber value={insights.cost_usd} usd suffix={unknown > 0 ? "+" : ""} />,
      ...(unknown > 0 && {
        note: `${String(unknown)} ${unknown === 1 ? "step" : "steps"} reported no cost`,
      }),
    },
    {
      label: "Average cost per task",
      value:
        insights.cost_per_task_usd === null ? (
          "—"
        ) : (
          <CompactNumber value={insights.cost_per_task_usd} usd />
        ),
      ...(insights.cost_per_task_usd === null && { note: "No task done" }),
    },
    {
      label: "Needed a human",
      value: formatShare(insights.needed_person_share),
      note: "of finished runs",
      drill: drillTo(scope, { needed_person: true }),
    },
    {
      label: "Merged by fact",
      value: formatShare(insights.auto_merged_share),
      note: "of merged PRs",
      drill: drillTo(scope, { merge: "auto_merged" }),
    },
  ];
}

/**
 * The headline numbers, of one project or of every one together (Home); with `scope` (one project's overview), Runs,
 * Needed a human and the auto merged share link to their runs.
 */
export function InsightTiles({
  insights,
  scope,
}: {
  insights: Schemas["Insights"];
  scope?: DrillScope;
}) {
  return <StatTiles tiles={tiles(insights, scope)} />;
}

/** The project overview; per-stage numbers belong to a workflow, in its own dashboard. */
export function ProjectInsightsView({
  insights,
  scope,
}: {
  insights: ProjectInsights;
  /** The project and range its counts link to. */
  scope: DrillScope;
}) {
  return (
    <div className="flex flex-col gap-6">
      <InsightTiles insights={insights} scope={scope} />
      <DayCharts days={insights.days} merged={insights.merged_days} scope={scope} />
      <TrendCharts insights={insights} scope={scope} />
      <TokensSection insights={insights} />
    </div>
  );
}
