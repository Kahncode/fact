import { useState } from "react";

import type { Schemas } from "@/api/client";
import { Button } from "@/components/ui/button";
import { BUCKETS, dayTotal } from "@/lib/insights";
import { cn } from "@/lib/utils";

type DayRuns = Schemas["DayRuns"];

// Runs per day by how they ended (docs/spec/11-ui-and-notifications.md, Insights): stacked bars, one per UTC day,
// following the dataviz rules: the buckets' colours differ in lightness (`--chart-*`), a 2px surface gap between
// segments, 4px rounded tops anchored to the baseline, a recessive grid, a legend naming every bucket, a tooltip per
// day and a table view with the same numbers.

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
function axisTop(days: readonly DayRuns[]): number {
  const busiest = Math.max(0, ...days.map(dayTotal));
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
function segments(day: DayRuns, top: number) {
  const shown = BUCKETS.filter((bucket) => day[bucket.key] > 0);
  const heights = shown.map((bucket) => (day[bucket.key] / top) * HEIGHT);
  return shown.map((bucket, index) => {
    const below = heights.slice(0, index).reduce((sum, height) => sum + height, 0);
    const height = heights[index] ?? 0;
    return { bucket, y: HEIGHT - below - height, height, last: index === shown.length - 1 };
  });
}

function Bar({ day, x, width, top }: { day: DayRuns; x: number; width: number; top: number }) {
  return (
    <>
      {segments(day, top).map(({ bucket, y, height, last }, index) => {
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
function Tooltip({ day, index, count }: { day: DayRuns; index: number; count: number }) {
  const right = index < count / 2;
  const edge = `${String(((right ? index + 1 : index) / count) * 100)}%`;
  return (
    <div
      role="tooltip"
      style={right ? { left: edge } : { right: `calc(100% - ${edge})` }}
      className="pointer-events-none absolute top-0 z-10 mx-1 w-max rounded-md border bg-popover px-3 py-2 text-xs shadow-sm"
    >
      <p className="mb-1 font-medium">{dayLabel(day.day)}</p>
      {BUCKETS.map((bucket) => (
        <p key={bucket.key} className="flex items-center gap-2">
          <span aria-hidden="true" className={cn("size-2.5 rounded-sm", bucket.swatch)} />
          <span className="text-muted-foreground">{bucket.label}</span>
          <span className="ml-auto pl-3 font-mono font-bold">{day[bucket.key]}</span>
        </p>
      ))}
    </div>
  );
}

function Legend({ days }: { days: readonly DayRuns[] }) {
  return (
    <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {BUCKETS.map((bucket) => (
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

function RunsTable({ days }: { days: readonly DayRuns[] }) {
  return (
    <div className="overflow-x-auto">
      <table aria-label="Runs per day" className="w-full text-sm">
        <thead className="text-left text-muted-foreground">
          <tr>
            <th className="py-1 pr-4 font-normal">Day</th>
            {BUCKETS.map((bucket) => (
              <th key={bucket.key} className="py-1 pr-4 text-right font-normal">
                {bucket.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="font-mono">
          {days.map((day) => (
            <tr key={day.day} className="border-t">
              <td className="py-1 pr-4 font-sans">{dayLabel(day.day)}</td>
              {BUCKETS.map((bucket) => (
                <td key={bucket.key} className="py-1 pr-4 text-right">
                  {day[bucket.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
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

function Bars({ days, onHover }: { days: readonly DayRuns[]; onHover: (index: number) => void }) {
  const top = axisTop(days);
  const slot = WIDTH / Math.max(1, days.length);
  const width = Math.max(2, Math.min(slot * 0.7, 32));
  return (
    <>
      {days.map((day, index) => (
        <g key={day.day}>
          <Bar day={day} x={index * slot + (slot - width) / 2} width={width} top={top} />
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

function Plot({ days }: { days: readonly DayRuns[] }) {
  const [hovered, setHovered] = useState<number | null>(null);
  const total = days.reduce((sum, day) => sum + dayTotal(day), 0);
  const hoveredDay = hovered === null ? undefined : days[hovered];
  const first = days[0];
  const last = days.at(-1);
  return (
    <div className="flex gap-2">
      <YAxis top={axisTop(days)} />
      <div className="relative min-w-0 flex-1">
        <svg
          role="img"
          aria-label={`Runs per day: ${String(total)} runs over ${String(days.length)} days`}
          viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`}
          className="h-44 w-full overflow-visible"
          preserveAspectRatio="none"
          onMouseLeave={() => {
            setHovered(null);
          }}
        >
          <Gridlines />
          <Bars days={days} onHover={setHovered} />
        </svg>
        {hoveredDay && hovered !== null && (
          <Tooltip day={hoveredDay} index={hovered} count={days.length} />
        )}
        <div aria-hidden="true" className="mt-1 flex justify-between text-xs text-muted-foreground">
          <span>{first && dayLabel(first.day)}</span>
          <span>{last && dayLabel(last.day)}</span>
        </div>
      </div>
    </div>
  );
}

export function RunsChart({ days }: { days: readonly DayRuns[] }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section aria-labelledby="runs-per-day" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="runs-per-day" className="text-lg font-semibold">
          Runs per day
        </h2>
        <Button
          variant="outline"
          size="sm"
          aria-pressed={asTable}
          onClick={() => {
            setAsTable(!asTable);
          }}
        >
          Show as table
        </Button>
      </div>
      <Legend days={days} />
      {asTable ? <RunsTable days={days} /> : <Plot days={days} />}
    </section>
  );
}
