import { useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";

import { Tooltip } from "@/components/ui/tooltip";
import { dayTitle } from "@/lib/day-chart";
import { cn } from "@/lib/utils";

// A stage table's sparkline (docs/spec/11-ui-and-notifications.md, Workflow dashboard, Stages): a daily median over the
// window as a line, broken on days without one. The pointer picks the nearest day and, once focused, the arrow keys move
// between days; the day picked is ringed and its tooltip says the day, the median and the runs.

const FOCUS_RING =
  "rounded-xs focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";

function runs(count: number): string {
  return `${String(count)} ${count === 1 ? "run" : "runs"}`;
}

/** One day of a sparkline: its median, or none on a day without one, and the runs it counts. */
export interface SparkDay {
  day: string;
  median: number | null;
  runs: number;
  /** The runs the median leaves out (of unknown cost). */
  unknown?: number;
}

const SPARK = { width: 96, height: 24 };

function dayTip(day: SparkDay, format: (value: number) => string): ReactNode {
  const unknown = day.unknown ? `, ${String(day.unknown)} of unknown cost` : "";
  return (
    <span className="flex flex-col gap-0.5">
      <span className="font-medium">{dayTitle(day.day)}</span>
      {day.median === null ? (
        <span className="text-muted-foreground">
          {day.runs > 0 ? `${runs(day.runs)}${unknown}` : "No run reached the stage"}
        </span>
      ) : (
        <>
          <span>
            Median <span className="font-mono font-bold">{format(day.median)}</span>
          </span>
          <span>
            {runs(day.runs)}
            {unknown}
          </span>
        </>
      )}
    </span>
  );
}

/** The daily median as a line, broken on days without one (a lone day is a dot), and the day pointed at ringed. */
function SparkLine({ days, active }: { days: readonly SparkDay[]; active: number | null }) {
  const values = days.map((day) => day.median);
  const top = Math.max(0, ...values.map((value) => value ?? 0)) || 1;
  const step = SPARK.width / Math.max(1, values.length - 1);
  const x = (index: number) => (values.length === 1 ? SPARK.width / 2 : index * step);
  const y = (value: number) => SPARK.height - 2 - (value / top) * (SPARK.height - 4);
  const segments: number[][] = [];
  values.forEach((value, index) => {
    if (value === null) return;
    const last = segments.at(-1);
    if (last?.at(-1) === index - 1) last.push(index);
    else segments.push([index]);
  });
  const marked = active === null ? null : values[active];
  return (
    <svg
      aria-hidden="true"
      width={SPARK.width}
      height={SPARK.height}
      viewBox={`0 0 ${String(SPARK.width)} ${String(SPARK.height)}`}
      className="block overflow-visible"
    >
      {active !== null && (
        <line
          x1={x(active)}
          x2={x(active)}
          y1={0}
          y2={SPARK.height}
          strokeWidth={1}
          className="stroke-border"
        />
      )}
      {segments.map((indexes) =>
        indexes.length === 1 ? (
          <circle
            key={indexes[0]}
            cx={x(indexes[0] ?? 0)}
            cy={y(values[indexes[0] ?? 0] ?? 0)}
            r={1.5}
            className="fill-sage-ink"
          />
        ) : (
          <polyline
            key={indexes[0]}
            points={indexes
              .map((index) => `${String(x(index))},${String(y(values[index] ?? 0))}`)
              .join(" ")}
            fill="none"
            strokeWidth={1.5}
            strokeLinejoin="round"
            className="stroke-sage-ink"
          />
        ),
      )}
      {active !== null && marked !== null && marked !== undefined && (
        <circle
          cx={x(active)}
          cy={y(marked)}
          r={2.5}
          strokeWidth={1.5}
          className="fill-card stroke-sage-ink"
        />
      )}
    </svg>
  );
}

/** The day an arrow key (Home, End) moves to from `current`; none for another key. */
function keyedDay(key: string, current: number, length: number): number | null {
  if (key === "ArrowLeft") return current - 1;
  if (key === "ArrowRight") return current + 1;
  if (key === "Home") return 0;
  if (key === "End") return length - 1;
  return null;
}

/**
 * A sparkline whose days have a tooltip: the pointer picks the nearest day, and once focused the arrow keys (Home,
 * End) move between days. One tab stop and one tooltip per sparkline, however many days the window has.
 */
export function Sparkline({
  label,
  days,
  format,
}: {
  label: string;
  days: readonly SparkDay[];
  format: (value: number) => string;
}) {
  const [active, setActive] = useState<number | null>(null);
  const lastKnown = days.findLastIndex((day) => day.median !== null);
  const at = (index: number) => Math.min(days.length - 1, Math.max(0, index));
  const onMove = (event: MouseEvent<HTMLSpanElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (box.width === 0 || days.length < 2) {
      setActive(days.length - 1);
      return;
    }
    setActive(at(Math.round(((event.clientX - box.left) / box.width) * (days.length - 1))));
  };
  const onKey = (event: KeyboardEvent<HTMLSpanElement>) => {
    const next = keyedDay(event.key, active ?? Math.max(0, lastKnown), days.length);
    if (next === null) return;
    event.preventDefault();
    setActive(at(next));
  };
  const day = active === null ? undefined : days[active];
  if (days.length === 0) return <span style={{ width: SPARK.width }} />;
  return (
    <Tooltip content={day ? dayTip(day, format) : `${label}: point at a day`}>
      <span
        role="img"
        aria-label={`${label}, day by day: the arrow keys move between days`}
        tabIndex={0}
        className={cn("shrink-0 cursor-crosshair", FOCUS_RING)}
        onMouseMove={onMove}
        onMouseLeave={() => {
          setActive(null);
        }}
        onFocus={() => {
          setActive(Math.max(0, lastKnown));
        }}
        onBlur={() => {
          setActive(null);
        }}
        onKeyDown={onKey}
      >
        <SparkLine days={days} active={active} />
      </span>
    </Tooltip>
  );
}
