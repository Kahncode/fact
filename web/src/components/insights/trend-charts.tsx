import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Gridlines } from "@/components/insights/day-charts";
import { HEIGHT, WIDTH, dayLabel, topRounded } from "@/lib/day-chart";
import { formatUsd } from "@/lib/format";
import { formatCost } from "@/lib/insights";
import { cn } from "@/lib/utils";

// Cost per day and human actions per day (docs/spec/11-ui-and-notifications.md, Insights), in the frame and styling of
// the per-day charts (`day-charts.tsx`): one column per UTC day, a recessive grid, a legend with totals and a tooltip
// beside the hovered day. Cost: known cost bars, and a marker on days with steps that reported no cost (unknown, never
// 0). Human actions: opened and resolved side by side, and the backlog still open at each day's end as a line.

type DayCost = Schemas["DayCost"];
type DayActions = Schemas["DayActions"];

interface FrameProps<T extends { day: string }> {
  title: string;
  id: string;
  summary: string; // the SVG's accessible name
  days: readonly T[];
  axis: readonly [string, string]; // the top and middle gridlines' labels
  legend: ReactNode;
  marks: (day: T, x: number, slot: number) => ReactNode;
  overlay?: ReactNode;
  tooltip: (day: T) => ReactNode;
}

function Swatch({ className }: { className: string }) {
  return <span aria-hidden="true" className={cn("size-3 rounded-sm", className)} />;
}

function Entry({ swatch, label, value }: { swatch: string; label: string; value: string }) {
  return (
    <li className="flex items-center gap-1.5">
      <Swatch className={swatch} />
      {label}
      <span className="font-mono font-bold">{value}</span>
    </li>
  );
}

function TipRow({ swatch, label, value }: { swatch: string; label: string; value: string }) {
  return (
    <p className="flex items-center gap-2">
      <span aria-hidden="true" className={cn("size-2.5 rounded-sm", swatch)} />
      <span className="text-muted-foreground">{label}</span>
      <span className="ml-auto pl-3 font-mono font-bold">{value}</span>
    </p>
  );
}

function Frame<T extends { day: string }>(props: FrameProps<T>) {
  const { title, id, days, axis } = props;
  const [hovered, setHovered] = useState<number | null>(null);
  const slot = WIDTH / Math.max(1, days.length);
  const day = hovered === null ? undefined : days[hovered];
  const right = hovered !== null && hovered < days.length / 2;
  const edge =
    hovered === null ? "0%" : `${String(((right ? hovered + 1 : hovered) / days.length) * 100)}%`;
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-3">
      <h2 id={id} className="text-lg font-semibold">
        {title}
      </h2>
      <ul aria-label={`${title} legend`} className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
        {props.legend}
      </ul>
      <div className="flex gap-2">
        <div
          aria-hidden="true"
          className="flex flex-col justify-between pb-5 text-right font-mono text-xs text-muted-foreground"
        >
          <span>{axis[0]}</span>
          <span>{axis[1]}</span>
          <span>0</span>
        </div>
        <div className="relative min-w-0 flex-1">
          <svg
            role="img"
            aria-label={props.summary}
            viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`}
            className="h-44 w-full overflow-visible"
            preserveAspectRatio="none"
            onMouseLeave={() => {
              setHovered(null);
            }}
          >
            <Gridlines />
            {days.map((entry, index) => (
              <g key={entry.day}>
                {props.marks(entry, index * slot, slot)}
                <rect
                  x={index * slot}
                  y={0}
                  width={slot}
                  height={HEIGHT}
                  fill="transparent"
                  onMouseEnter={() => {
                    setHovered(index);
                  }}
                />
              </g>
            ))}
            {props.overlay}
          </svg>
          {day && (
            <div
              role="tooltip"
              style={right ? { left: edge } : { right: `calc(100% - ${edge})` }}
              className="pointer-events-none absolute top-0 z-10 mx-1 w-max rounded-md border bg-popover px-3 py-2 text-xs shadow-sm"
            >
              <p className="mb-1 font-medium">{dayLabel(day.day)}</p>
              {props.tooltip(day)}
            </div>
          )}
          <div
            aria-hidden="true"
            className="mt-1 flex justify-between text-xs text-muted-foreground"
          >
            <span>{days[0] && dayLabel(days[0].day)}</span>
            <span>{days.at(-1) && dayLabel(days.at(-1)?.day ?? "")}</span>
          </div>
        </div>
      </div>
    </section>
  );
}

/** The axis' top: the largest value rounded up to a half step of its magnitude; 1 when there is none. */
function niceTop(largest: number): number {
  if (largest <= 0) return 1;
  const step = 10 ** Math.floor(Math.log10(largest)) / 2;
  return Math.ceil(largest / step) * step;
}

function barWidth(slot: number, share: number): number {
  return Math.max(2, Math.min(slot * share, 32));
}

const COST = "fill-chart-other";
const UNKNOWN = "fill-status-waiting";

/** Known cost per day; a day with steps that reported no cost gets a marker at its baseline. */
export function CostChart({ days }: { days: readonly DayCost[] }) {
  const top = niceTop(Math.max(0, ...days.map((day) => Number(day.cost_usd))));
  const total = days.reduce((sum, day) => sum + Number(day.cost_usd), 0);
  const unknown = days.reduce((sum, day) => sum + day.cost_unknown_steps, 0);
  const steps = (count: number) => `${String(count)} ${count === 1 ? "step" : "steps"}`;
  return (
    <Frame
      title="Cost per day"
      id="cost-per-day"
      summary={`Cost per day: ${formatCost(String(total), unknown)} over ${String(days.length)} days`}
      days={days}
      axis={[formatUsd(top), formatUsd(top / 2)]}
      legend={
        <>
          <Entry
            swatch="bg-chart-other"
            label="Known cost"
            value={formatCost(String(total), unknown)}
          />
          {unknown > 0 && (
            <Entry swatch="bg-status-waiting" label="Reported no cost" value={steps(unknown)} />
          )}
        </>
      }
      marks={(day, x, slot) => {
        const width = barWidth(slot, 0.7);
        const height = (Number(day.cost_usd) / top) * HEIGHT;
        const left = x + (slot - width) / 2;
        return (
          <>
            {height > 0 && (
              <path
                d={topRounded(left, HEIGHT - height, width, Math.max(1, height))}
                className={COST}
              />
            )}
            {day.cost_unknown_steps > 0 && (
              <rect x={left} y={HEIGHT - 4} width={width} height={4} className={UNKNOWN} />
            )}
          </>
        );
      }}
      tooltip={(day) => (
        <>
          <TipRow swatch="bg-chart-other" label="Known cost" value={formatUsd(day.cost_usd)} />
          {day.cost_unknown_steps > 0 && (
            <TipRow
              swatch="bg-status-waiting"
              label="Reported no cost"
              value={steps(day.cost_unknown_steps)}
            />
          )}
        </>
      )}
    />
  );
}

const OPENED = { fill: "fill-chart-failed", swatch: "bg-chart-failed" };
const RESOLVED = { fill: "fill-chart-merged-by-fact", swatch: "bg-chart-merged-by-fact" };

function backlogLine(days: readonly DayActions[], top: number): string {
  const slot = WIDTH / Math.max(1, days.length);
  return days
    .map(
      (day, index) =>
        `${String(index * slot + slot / 2)},${String(HEIGHT - (day.outstanding / top) * HEIGHT)}`,
    )
    .join(" ");
}

/** Human actions opened and resolved each day, and the backlog still open at each day's end. */
export function ActionsChart({ days }: { days: readonly DayActions[] }) {
  const largest = Math.max(
    0,
    ...days.flatMap((day) => [day.opened, day.resolved, day.outstanding]),
  );
  const top = Math.max(2, largest + (largest % 2));
  const opened = days.reduce((sum, day) => sum + day.opened, 0);
  const resolved = days.reduce((sum, day) => sum + day.resolved, 0);
  const now = days.at(-1)?.outstanding ?? 0;
  return (
    <Frame
      title="Human actions per day"
      id="human-actions-per-day"
      summary={`Human actions per day: ${String(opened)} opened, ${String(resolved)} resolved, ${String(now)} outstanding`}
      days={days}
      axis={[String(top), String(top / 2)]}
      legend={
        <>
          <Entry swatch={OPENED.swatch} label="Opened" value={String(opened)} />
          <Entry swatch={RESOLVED.swatch} label="Resolved" value={String(resolved)} />
          <Entry swatch="bg-foreground" label="Outstanding now" value={String(now)} />
        </>
      }
      marks={(day, x, slot) => {
        const width = barWidth(slot, 0.32);
        const middle = x + slot / 2;
        return [
          { value: day.opened, left: middle - width - 1, fill: OPENED.fill },
          { value: day.resolved, left: middle + 1, fill: RESOLVED.fill },
        ].map(({ value, left, fill }) =>
          value > 0 ? (
            <path
              key={fill}
              d={topRounded(left, HEIGHT - (value / top) * HEIGHT, width, (value / top) * HEIGHT)}
              className={fill}
            />
          ) : null,
        );
      }}
      overlay={
        <polyline
          points={backlogLine(days, top)}
          fill="none"
          className="pointer-events-none stroke-foreground"
          strokeWidth={2}
          strokeLinejoin="round"
          vectorEffect="non-scaling-stroke"
        />
      }
      tooltip={(day) => (
        <>
          <TipRow swatch={OPENED.swatch} label="Opened" value={String(day.opened)} />
          <TipRow swatch={RESOLVED.swatch} label="Resolved" value={String(day.resolved)} />
          <TipRow
            swatch="bg-foreground"
            label="Outstanding at day's end"
            value={String(day.outstanding)}
          />
        </>
      )}
    />
  );
}

/** Cost per day beside human actions per day, side by side on a wide window. */
export function TrendCharts({ insights }: { insights: Schemas["Insights"] }) {
  return (
    <div className="grid items-start gap-6 xl:grid-cols-2">
      <CostChart days={insights.cost_days} />
      <ActionsChart days={insights.action_days} />
    </div>
  );
}
