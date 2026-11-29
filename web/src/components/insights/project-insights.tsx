import type { Schemas } from "@/api/client";
import { RunsChart } from "@/components/insights/runs-chart";
import { StagesTable, WhereRunsFail } from "@/components/insights/stages";
import { StatTiles, type Tile } from "@/components/insights/stat-tiles";
import { formatUsd } from "@/lib/format";
import { formatCost, formatShare } from "@/lib/insights";

type ProjectInsights = Schemas["ProjectInsights"];

// The project view (docs/spec/11-ui-and-notifications.md, Insights): runs per day by outcome, the headline numbers,
// then cost, time and retries per stage and where runs fail.

function tiles(insights: Schemas["Insights"]): Tile[] {
  const unknown = insights.cost_unknown_steps;
  return [
    { label: "Runs", value: String(insights.runs) },
    { label: "Tasks done", value: String(insights.tasks_done) },
    {
      label: "Cost",
      value: formatCost(insights.cost_usd, unknown),
      ...(unknown > 0 && {
        note: `${String(unknown)} ${unknown === 1 ? "step" : "steps"} reported no cost`,
      }),
    },
    {
      label: "Cost per task",
      value: insights.cost_per_task_usd === null ? "—" : formatUsd(insights.cost_per_task_usd),
      ...(insights.cost_per_task_usd === null && { note: "No task done" }),
    },
    {
      label: "Needed a person",
      value: formatShare(insights.needed_person_share),
      note: "of finished runs",
    },
    {
      label: "Auto-merged",
      value: formatShare(insights.auto_merged_share),
      note: "of merged change sets",
    },
  ];
}

/** The headline numbers, of one project or of every one together (Home). */
export function InsightTiles({ insights }: { insights: Schemas["Insights"] }) {
  return <StatTiles tiles={tiles(insights)} />;
}

export function ProjectInsightsView({ insights }: { insights: ProjectInsights }) {
  return (
    <>
      <InsightTiles insights={insights} />
      <RunsChart days={insights.days} />
      <section aria-labelledby="per-stage" className="flex flex-col gap-2">
        <h2 id="per-stage" className="text-lg font-semibold">
          Per stage
        </h2>
        <StagesTable stages={insights.stages} />
      </section>
      <WhereRunsFail stages={insights.stages} />
    </>
  );
}
