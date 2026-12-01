import { useState, type ReactNode, type RefObject } from "react";

import { WIDTH, dayLabel } from "@/lib/day-chart";
import { columns, labelEvery, weekTicks, type Columns } from "@/lib/trend-chart";
import { useElementWidth } from "@/lib/use-element-width";
import { cn } from "@/lib/utils";

// The frame of the Insights trend charts (docs/spec/11-ui-and-notifications.md, Insights): the chart's title, its
// headline figures, a legend, then the plot, drawn at its measured width (never stretched), with a column per UTC day
// that highlights under the pointer and a tooltip beside it, on the side with more room.

export interface Figure {
  label: string;
  value: string;
  note?: string;
}

export interface LegendEntry {
  label: string;
  mark: "bar" | "area" | "line" | "ring";
  colour: string; // a `bg-*` class for bar and area, `border-*` for line and ring
}

export interface PlotProps<T extends { day: string }> {
  days: readonly T[];
  hovered: number | null;
  at: Columns;
}

interface TrendChartProps<T extends { day: string }> {
  title: string;
  id: string;
  summary: string; // the plot's accessible name
  days: readonly T[];
  figures: readonly Figure[];
  legend: readonly LegendEntry[];
  height: number; // the plot's, date labels included
  gutters: { left: number; right: number };
  plot: (props: PlotProps<T>) => ReactNode;
  /** Drawn over the plot, outside its image, for marks of its own to click (a version line). */
  overlay?: (props: PlotProps<T>) => ReactNode;
  tooltip: (day: T) => ReactNode;
  /** Beside the title, such as a switch between views of the chart. */
  controls?: ReactNode;
  /** The heading's level: 2 on a page, 3 in a panel. */
  level?: 2 | 3;
}

function Figures({ title, figures }: { title: string; figures: readonly Figure[] }) {
  return (
    <dl aria-label={`${title} figures`} className="flex flex-wrap gap-x-6 gap-y-2">
      {figures.map((figure) => (
        <div key={figure.label} className="flex flex-col">
          <dd className="font-mono text-xl font-bold tabular-nums">
            {figure.value}
            {figure.note && (
              <span className="ml-1.5 text-xs font-normal text-muted-foreground">
                {figure.note}
              </span>
            )}
          </dd>
          <dt className="order-last text-xs text-muted-foreground">{figure.label}</dt>
        </div>
      ))}
    </dl>
  );
}

const MARKS: Record<LegendEntry["mark"], string> = {
  bar: "size-2.5 rounded-sm",
  area: "size-2.5 rounded-sm opacity-40",
  line: "h-0 w-3.5 border-t-2",
  ring: "size-2.5 rounded-full border-2",
};

function Legend({ title, entries }: { title: string; entries: readonly LegendEntry[] }) {
  return (
    <ul aria-label={`${title} legend`} className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {entries.map((entry) => (
        <li key={entry.label} className="flex items-center gap-1.5">
          <span aria-hidden="true" className={cn(MARKS[entry.mark], entry.colour)} />
          {entry.label}
        </li>
      ))}
    </ul>
  );
}

/** A tooltip line: a swatch, what it is, its value. */
export function TipRow({ swatch, label, value }: { swatch: string; label: string; value: string }) {
  return (
    <p className="flex items-center gap-2">
      <span aria-hidden="true" className={cn("size-2.5 rounded-sm", swatch)} />
      <span className="text-muted-foreground">{label}</span>
      <span className="ml-auto pl-3 font-mono font-bold">{value}</span>
    </p>
  );
}

/** Horizontal gridlines at `ticks`, each labelled in the left gutter; the baseline solid, the others dotted. */
export function YGrid({
  at,
  ticks,
  y,
  format,
}: {
  at: Columns;
  ticks: readonly number[];
  y: (v: number) => number;
  format: (v: number) => string;
}) {
  return ticks.map((tick) => (
    <g key={tick}>
      <line
        x1={at.left}
        x2={at.right}
        y1={y(tick)}
        y2={y(tick)}
        className="stroke-line"
        strokeDasharray={tick === 0 ? undefined : "2 3"}
      />
      <text
        x={at.left - 8}
        y={y(tick) + 4}
        textAnchor="end"
        className="fill-muted-foreground font-mono text-[11px]"
      >
        {format(tick)}
      </text>
    </g>
  ));
}

/** A label at the right end of the plot, beside the value it names. */
export function EndLabel({
  at,
  y,
  children,
  className,
}: {
  at: Columns;
  y: number;
  children: ReactNode;
  className?: string;
}) {
  return (
    <text
      x={at.right + 6}
      y={y + 4}
      className={cn("fill-foreground font-mono text-[11px] font-semibold", className)}
    >
      {children}
    </text>
  );
}

function DateTicks({ days, at, y }: { days: readonly { day: string }[]; at: Columns; y: number }) {
  const last = days.length - 1;
  return weekTicks(days.length, labelEvery(at.slot)).map((index) => (
    <text
      key={index}
      x={index === 0 ? at.x(0) : index === last && last > 0 ? at.x(last + 1) : at.cx(index)}
      y={y}
      textAnchor={index === 0 ? "start" : index === last ? "end" : "middle"}
      className="fill-muted-foreground font-mono text-[11px]"
    >
      {dayLabel(days[index]?.day ?? "")}
    </text>
  ));
}

/** Each day's whole column is its hover target, wider and taller than its marks. */
function HitColumns({
  days,
  at,
  height,
  onHover,
}: {
  days: readonly { day: string }[];
  at: Columns;
  height: number;
  onHover: (index: number) => void;
}) {
  return days.map((entry, index) => (
    <rect
      key={entry.day}
      x={at.x(index)}
      y={0}
      width={at.slot}
      height={height}
      fill="transparent"
      onMouseEnter={() => {
        onHover(index);
      }}
    />
  ));
}

/** Beside the hovered day's column, on the side with more room, so it never covers what it describes. */
function Tooltip({
  at,
  index,
  count,
  title,
  children,
}: {
  at: Columns;
  index: number;
  count: number;
  title: string;
  children: ReactNode;
}) {
  const right = index < count / 2;
  return (
    <div
      role="tooltip"
      style={right ? { left: at.x(index + 1) + 6 } : { right: at.width - at.x(index) + 6 }}
      className="pointer-events-none absolute top-0 z-10 w-max rounded-md border bg-popover px-3 py-2 text-xs shadow-sm"
    >
      <p className="mb-1 font-medium">{title}</p>
      {children}
    </div>
  );
}

function Plot<T extends { day: string }>(props: TrendChartProps<T>) {
  const { days, height } = props;
  const [ref, measured] = useElementWidth();
  const [hovered, setHovered] = useState<number | null>(null);
  const at = columns(measured || WIDTH, days.length, props.gutters);
  const day = hovered === null ? undefined : days[hovered];
  return (
    <div ref={ref as RefObject<HTMLDivElement>} className="relative min-w-0">
      <svg
        role="img"
        aria-label={props.summary}
        viewBox={`0 0 ${String(at.width)} ${String(height)}`}
        height={height}
        className="block w-full overflow-visible"
        onMouseLeave={() => {
          setHovered(null);
        }}
      >
        {hovered !== null && (
          <rect
            x={at.x(hovered)}
            y={0}
            width={at.slot}
            height={height - 16}
            className="fill-foreground/5"
          />
        )}
        {props.plot({ days, hovered, at })}
        <DateTicks days={days} at={at} y={height - 2} />
        <HitColumns days={days} at={at} height={height} onHover={setHovered} />
      </svg>
      {props.overlay && (
        // over the plot but outside its image, so its controls are in the accessibility tree; it lets the pointer
        // through to the days' columns except on its own marks
        <svg
          viewBox={`0 0 ${String(at.width)} ${String(height)}`}
          height={height}
          className="pointer-events-none absolute inset-x-0 top-0 block w-full overflow-visible [&_[role=button]]:pointer-events-auto"
        >
          {props.overlay({ days, hovered, at })}
        </svg>
      )}
      {day && hovered !== null && (
        <Tooltip at={at} index={hovered} count={days.length} title={dayLabel(day.day)}>
          {props.tooltip(day)}
        </Tooltip>
      )}
    </div>
  );
}

export function TrendChart<T extends { day: string }>(props: TrendChartProps<T>) {
  const Heading = props.level === 3 ? "h3" : "h2";
  return (
    <section aria-labelledby={props.id} className="flex min-w-0 flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Heading
          id={props.id}
          className={props.level === 3 ? "text-base font-semibold" : "text-lg font-semibold"}
        >
          {props.title}
        </Heading>
        {props.controls}
      </div>
      {props.figures.length > 0 && <Figures title={props.title} figures={props.figures} />}
      <Legend title={props.title} entries={props.legend} />
      <Plot {...props} />
    </section>
  );
}
