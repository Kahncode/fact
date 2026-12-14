import { useState } from "react";

import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import { ClickHint, LegendLink } from "@/components/insights/chart-links";
import { Bars, Gridlines, SegmentLinks, YAxis, type Chart } from "@/components/insights/day-bars";
import { DayMarks, type Highlight } from "@/components/insights/day-marks";
import { Heading } from "@/components/ui/heading";
import { ChartTooltip } from "@/components/ui/tooltip";
import { HEIGHT, WIDTH, dayLabel, dayTitle } from "@/lib/day-chart";
import { drillTo, type DrillScope } from "@/lib/drill";
import { BUCKETS, MERGE_BUCKETS, axisTop, dayTotal, type Day } from "@/lib/insights";
import { cn } from "@/lib/utils";

// Per-day charts (docs/spec/11-ui-and-notifications.md, Insights): runs per day by how they ended, and change sets
// merged per day by whether a person acted first. Stacked bars, one per UTC day (`day-bars.tsx`),
// following the dataviz rules: the buckets' colors differ in lightness (`--chart-*`), a legend naming every bucket with
// its total, and a tooltip with each day's numbers. With a scope, each segment opens that day's runs of its bucket and each
// legend entry the window's (`chart-links.tsx`).

/** A count in the chart's unit: `1 run`, `12 runs`. */
function counted<K extends string>(count: number, chart: Chart<K>): string {
  return `${String(count)} ${count === 1 ? chart.one : chart.unit}`;
}

/** Beside the hovered day's column, on the side with more room, so it never covers the bar it describes. */
function Tooltip<K extends string>({
  chart,
  day,
  index,
  count,
  linked,
}: {
  chart: Chart<K>;
  day: Day<K>;
  index: number;
  count: number;
  linked: boolean;
}) {
  const right = index < count / 2;
  const edge = `${String(((right ? index + 1 : index) / count) * 100)}%`;
  return (
    <ChartTooltip
      title={dayTitle(day.day)}
      rows={[
        ...chart.buckets.map((bucket) => ({
          key: bucket.key,
          label: bucket.label,
          value: day[bucket.key],
          swatch: bucket.swatch,
        })),
        { key: "total", label: "Total", value: counted(dayTotal(day, chart.buckets), chart) },
      ]}
      footer={linked && <ClickHint>Click: open these runs</ClickHint>}
      style={right ? { left: edge } : { right: `calc(100% - ${edge})` }}
      className="top-0 mx-1"
    />
  );
}

function Legend<K extends string>({
  chart,
  days,
  scope,
}: {
  chart: Chart<K>;
  days: readonly Day<K>[];
  scope: DrillScope | undefined;
}) {
  return (
    <ul aria-label={`${chart.title} legend`} className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {chart.buckets.map((bucket) => {
        const entry = (
          <>
            <span aria-hidden="true" className={cn("size-3 rounded-xs", bucket.swatch)} />
            {bucket.label}
            <span className="font-mono font-bold">
              <CompactNumber value={days.reduce((sum, day) => sum + day[bucket.key], 0)} />
            </span>
          </>
        );
        const drill = drillTo(scope, chart.filter(bucket.key));
        return (
          <li key={bucket.key} className="flex items-center gap-1.5">
            {drill ? <LegendLink drill={drill}>{entry}</LegendLink> : entry}
          </li>
        );
      })}
    </ul>
  );
}

function Plot<K extends string>({
  chart,
  days,
  highlight,
  scope,
}: {
  chart: Chart<K>;
  days: readonly Day<K>[];
  highlight: Highlight;
  scope: DrillScope | undefined;
}) {
  const [hovered, setHovered] = useState<number | null>(null);
  const total = days.reduce((sum, day) => sum + dayTotal(day, chart.buckets), 0);
  const hoveredDay = hovered === null ? undefined : days[hovered];
  const first = days[0];
  const last = days.at(-1);
  return (
    <div className="flex gap-2">
      <YAxis top={axisTop(days, chart.buckets)} />
      <div className="relative min-w-0 flex-1">
        <div
          className="relative h-44"
          onMouseLeave={() => {
            setHovered(null);
          }}
        >
          <svg
            role="img"
            aria-label={`${chart.title}: ${String(total)} ${chart.unit} over ${String(days.length)} days`}
            viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`}
            className="h-full w-full overflow-visible"
            preserveAspectRatio="none"
          >
            <Gridlines />
            <Bars chart={chart} days={days} highlight={highlight} onHover={setHovered} />
          </svg>
          {scope && <SegmentLinks chart={chart} days={days} scope={scope} onHover={setHovered} />}
        </div>
        <DayMarks days={days} highlight={highlight} />
        {hoveredDay && hovered !== null && (
          <Tooltip
            chart={chart}
            day={hoveredDay}
            index={hovered}
            count={days.length}
            linked={scope !== undefined}
          />
        )}
        <div aria-hidden="true" className="mt-1 flex justify-between text-xs text-muted-foreground">
          <span>{first && dayLabel(first.day)}</span>
          <span>{last && dayLabel(last.day)}</span>
        </div>
      </div>
    </div>
  );
}

function DayChart<K extends string>({
  chart,
  days,
  highlight,
  scope,
}: {
  chart: Chart<K>;
  days: readonly Day<K>[];
  highlight: Highlight;
  scope: DrillScope | undefined;
}) {
  return (
    <section aria-labelledby={chart.id} className="flex min-w-0 flex-col gap-3">
      <Heading id={chart.id} level="section">
        {chart.title}
      </Heading>
      <Legend chart={chart} days={days} scope={scope} />
      <Plot chart={chart} days={days} highlight={highlight} scope={scope} />
    </section>
  );
}

/** The Runs page's name of each bucket of runs per day. */
const RUN_BUCKET = {
  auto_merged: "auto_merged",
  human_review: "human_review",
  other: "other",
  failed: "failed",
} as const;

const RUNS: Chart<keyof typeof RUN_BUCKET> = {
  title: "Runs per day",
  id: "runs-per-day",
  unit: "runs",
  one: "run",
  buckets: BUCKETS,
  filter: (bucket, day) => ({ day, bucket: RUN_BUCKET[bucket] }),
};
const MERGES: Chart<(typeof MERGE_BUCKETS)[number]["key"]> = {
  title: "Change sets merged per day",
  id: "change-sets-merged-per-day",
  unit: "change sets",
  one: "change set",
  buckets: MERGE_BUCKETS,
  // the runs whose change set merged that day (or in the window), after a person acted or with no one acting
  filter: (bucket, day) => ({ day, merged: bucket === "needed_person" ? "person" : "no_person" }),
};

/**
 * Change sets merged per day beside runs per day, side by side on a wide window; with `highlight` (a workflow version's
 * days), those days in full color and marked under the axis, the others faded.
 */
export function DayCharts({
  days,
  merged,
  highlight,
  scope,
}: {
  days: readonly Schemas["DayRuns"][];
  merged: readonly Schemas["DayMerges"][];
  highlight?: Highlight;
  /** Where the segments and legend entries link; none: no links. */
  scope?: DrillScope;
}) {
  // both charts count every version's runs and merges, the version's days only highlighted: their links name none
  const linked = scope && { ...scope, version: undefined };
  return (
    <div className="grid items-start gap-6 xl:grid-cols-2">
      <DayChart chart={MERGES} days={merged} highlight={highlight} scope={linked} />
      <DayChart chart={RUNS} days={days} highlight={highlight} scope={linked} />
    </div>
  );
}
