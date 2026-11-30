import { useState } from "react";

import type { Schemas } from "@/api/client";
import { BUCKETS, MERGE_BUCKETS, dayTotal, type Bucket, type Day } from "@/lib/insights";
import { cn } from "@/lib/utils";

// Per-day charts (docs/spec/11-ui-and-notifications.md, Insights): runs per day by how they ended, and PRs merged per
// day by whether a person acted first. Stacked bars, one per UTC day,
// following the dataviz rules: the buckets' colours differ in lightness (`--chart-*`), a 2px surface gap between
// segments, 4px rounded tops anchored to the baseline, a recessive grid, a legend naming every bucket with its
// total, and a tooltip with each day's numbers.

const WIDTH = 720;
const HEIGHT = 176; // the SVG is `h-44`: stretched only sideways
const GAP = 2;
const RADIUS = 4;

const dayFormat = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

function dayLabel(day: string): string {
  return dayFormat.format(new Date(`${day}T00:00:00Z`));
}

/** The y axis' top: the busiest day rounded up to an even number, so the middle gridline is whole. */
function axisTop<K extends string>(days: readonly Day<K>[], buckets: readonly Bucket<K>[]): number {
  const busiest = Math.max(0, ...days.map((day) => dayTotal(day, buckets)));
  return Math.max(2, busiest + (busiest % 2));
}

function topRounded(x: number, y: number, width: number, height: number): string {
  const r = Math.min(RADIUS, width / 2, height);
  return [
    `M ${String(x)} ${String(y + height)}`,
    `V ${String(y + r)}`,
    `Q ${String(x)} ${String(y)} ${String(x + r)} ${String(y)}`,
    `H ${String(x + width - r)}`,
    `Q ${String(x + width)} ${String(y)} ${String(x + width)} ${String(y + r)}`,
    `V ${String(y + height)}`,
    "Z",
  ].join(" ");
}

/** Each shown segment's bucket, top and height, from the baseline up. */
function segments<K extends string>(day: Day<K>, buckets: readonly Bucket<K>[], top: number) {
  const shown = buckets.filter((bucket) => day[bucket.key] > 0);
  const heights = shown.map((bucket) => (day[bucket.key] / top) * HEIGHT);
  return shown.map((bucket, index) => {
    const below = heights.slice(0, index).reduce((sum, height) => sum + height, 0);
    const height = heights[index] ?? 0;
    return { bucket, y: HEIGHT - below - height, height, last: index === shown.length - 1 };
  });
}

interface Chart<K extends string> {
  title: string;
  id: string;
  unit: string; // what a bar counts, plural: "runs", "PRs"
  buckets: readonly Bucket<K>[];
}

function Bar<K extends string>({
  chart,
  day,
  x,
  width,
  top,
}: {
  chart: Chart<K>;
  day: Day<K>;
  x: number;
  width: number;
  top: number;
}) {
  return (
    <>
      {segments(day, chart.buckets, top).map(({ bucket, y, height, last }, index) => {
        const drawn = Math.max(1, height - (index > 0 ? GAP : 0)); // the gap sits under each segment above the first
        return last ? (
          <path key={bucket.key} d={topRounded(x, y, width, drawn)} className={bucket.fill} />
        ) : (
          <rect key={bucket.key} x={x} y={y} width={width} height={drawn} className={bucket.fill} />
        );
      })}
    </>
  );
}

/** Beside the hovered day's column, on the side with more room, so it never covers the bar it describes. */
function Tooltip<K extends string>({
  chart,
  day,
  index,
  count,
}: {
  chart: Chart<K>;
  day: Day<K>;
  index: number;
  count: number;
}) {
  const right = index < count / 2;
  const edge = `${String(((right ? index + 1 : index) / count) * 100)}%`;
  return (
    <div
      role="tooltip"
      style={right ? { left: edge } : { right: `calc(100% - ${edge})` }}
      className="pointer-events-none absolute top-0 z-10 mx-1 w-max rounded-md border bg-popover px-3 py-2 text-xs shadow-sm"
    >
      <p className="mb-1 font-medium">{dayLabel(day.day)}</p>
      {chart.buckets.map((bucket) => (
        <p key={bucket.key} className="flex items-center gap-2">
          <span aria-hidden="true" className={cn("size-2.5 rounded-sm", bucket.swatch)} />
          <span className="text-muted-foreground">{bucket.label}</span>
          <span className="ml-auto pl-3 font-mono font-bold">{day[bucket.key]}</span>
        </p>
      ))}
    </div>
  );
}

function Legend<K extends string>({ chart, days }: { chart: Chart<K>; days: readonly Day<K>[] }) {
  return (
    <ul aria-label={`${chart.title} legend`} className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {chart.buckets.map((bucket) => (
        <li key={bucket.key} className="flex items-center gap-1.5">
          <span aria-hidden="true" className={cn("size-3 rounded-sm", bucket.swatch)} />
          {bucket.label}
          <span className="font-mono font-bold">
            {days.reduce((sum, day) => sum + day[bucket.key], 0)}
          </span>
        </li>
      ))}
    </ul>
  );
}

function YAxis({ top }: { top: number }) {
  return (
    <div
      aria-hidden="true"
      className="flex flex-col justify-between pb-5 text-right font-mono text-xs text-muted-foreground"
    >
      <span>{top}</span>
      <span>{top / 2}</span>
      <span>0</span>
    </div>
  );
}

function Gridlines() {
  return (
    <>
      {[0, 0.5, 1].map((share) => (
        <line
          key={share}
          x1={0}
          x2={WIDTH}
          y1={HEIGHT * share}
          y2={HEIGHT * share}
          className="stroke-line"
          strokeWidth={1}
          vectorEffect="non-scaling-stroke"
        />
      ))}
    </>
  );
}

function Bars<K extends string>({
  chart,
  days,
  onHover,
}: {
  chart: Chart<K>;
  days: readonly Day<K>[];
  onHover: (index: number) => void;
}) {
  const top = axisTop(days, chart.buckets);
  const slot = WIDTH / Math.max(1, days.length);
  const width = Math.max(2, Math.min(slot * 0.7, 32));
  return (
    <>
      {days.map((day, index) => (
        <g key={day.day}>
          <Bar
            chart={chart}
            day={day}
            x={index * slot + (slot - width) / 2}
            width={width}
            top={top}
          />
          {/* The hit target is the day's whole column, wider and taller than its bar. */}
          <rect
            x={index * slot}
            y={0}
            width={slot}
            height={HEIGHT}
            fill="transparent"
            onMouseEnter={() => {
              onHover(index);
            }}
          />
        </g>
      ))}
    </>
  );
}

function Plot<K extends string>({ chart, days }: { chart: Chart<K>; days: readonly Day<K>[] }) {
  const [hovered, setHovered] = useState<number | null>(null);
  const total = days.reduce((sum, day) => sum + dayTotal(day, chart.buckets), 0);
  const hoveredDay = hovered === null ? undefined : days[hovered];
  const first = days[0];
  const last = days.at(-1);
  return (
    <div className="flex gap-2">
      <YAxis top={axisTop(days, chart.buckets)} />
      <div className="relative min-w-0 flex-1">
        <svg
          role="img"
          aria-label={`${chart.title}: ${String(total)} ${chart.unit} over ${String(days.length)} days`}
          viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`}
          className="h-44 w-full overflow-visible"
          preserveAspectRatio="none"
          onMouseLeave={() => {
            setHovered(null);
          }}
        >
          <Gridlines />
          <Bars chart={chart} days={days} onHover={setHovered} />
        </svg>
        {hoveredDay && hovered !== null && (
          <Tooltip chart={chart} day={hoveredDay} index={hovered} count={days.length} />
        )}
        <div aria-hidden="true" className="mt-1 flex justify-between text-xs text-muted-foreground">
          <span>{first && dayLabel(first.day)}</span>
          <span>{last && dayLabel(last.day)}</span>
        </div>
      </div>
    </div>
  );
}

function DayChart<K extends string>({ chart, days }: { chart: Chart<K>; days: readonly Day<K>[] }) {
  return (
    <section aria-labelledby={chart.id} className="flex min-w-0 flex-col gap-3">
      <h2 id={chart.id} className="text-lg font-semibold">
        {chart.title}
      </h2>
      <Legend chart={chart} days={days} />
      <Plot chart={chart} days={days} />
    </section>
  );
}

const RUNS = { title: "Runs per day", id: "runs-per-day", unit: "runs", buckets: BUCKETS };
const MERGES = {
  title: "PRs merged per day",
  id: "prs-merged-per-day",
  unit: "PRs",
  buckets: MERGE_BUCKETS,
};

/** PRs merged per day beside runs per day, side by side on a wide window. */
export function DayCharts({
  days,
  merged,
}: {
  days: readonly Schemas["DayRuns"][];
  merged: readonly Schemas["DayMerges"][];
}) {
  return (
    <div className="grid items-start gap-6 xl:grid-cols-2">
      <DayChart chart={MERGES} days={merged} />
      <DayChart chart={RUNS} days={days} />
    </div>
  );
}
