import type { Schemas } from "@/api/client";
import { SpreadChart } from "@/components/insights/spread-chart";
import { DOLLARS } from "@/components/insights/spread-format";
import type { DrillScope } from "@/lib/drill";
import type { VersionLine } from "@/lib/workflow-versions";

// What a run costs (docs/spec/ui-insights.md, Workflow dashboard), under How long a run takes and drawn
// the same way: each day the median cost of the finished runs that ended that day whose cost is known, with the band
// where half of them fall and the version lines. A run with a step that reported no cost stays out of the band (an
// unknown cost is never 0); each day with one gets a ring under the axis. A day's column opens that day's runs, the
// most expensive first, and the Median legend entry the window's.

type TimeDay = Schemas["TimeDay"];

export function RunCostChart({
  days,
  versions,
  picked,
  highlight,
  onPickVersion,
  scope,
}: {
  days: readonly TimeDay[];
  versions: readonly VersionLine[];
  picked: number | undefined;
  highlight: ((day: string) => boolean) | undefined;
  onPickVersion: (version: number) => void;
  /** The workflow, version and range its links carry. */
  scope: DrillScope;
}) {
  return (
    <SpreadChart
      title="What a run costs"
      id="run-cost"
      days={days.map((day) => ({
        day: day.day,
        spread: day.cost_usd,
        runs: day.cost_runs,
        unknown: day.cost_unknown_runs,
      }))}
      versions={versions}
      picked={picked}
      highlight={highlight}
      onPickVersion={onPickVersion}
      format={DOLLARS}
      drill={{
        to: (day) => ({
          ...scope,
          filter: { ...(day ? { ended_day: day } : { range_time: "ended" }), sort: "cost" },
        }),
        hint: "most expensive runs first",
      }}
    />
  );
}
