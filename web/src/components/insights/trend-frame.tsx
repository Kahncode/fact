import { useState, type ReactNode, type RefObject } from "react";

import { ClickHint, MarkLink, type TrendDrill } from "@/components/insights/chart-links";
import { Figures, Legend, type Figure, type LegendEntry } from "@/components/insights/trend-legend";
import { Heading } from "@/components/ui/heading";
import { ChartTooltip, type ChartTooltipRow } from "@/components/ui/tooltip";
import { WIDTH, dayLabel, dayTitle } from "@/lib/day-chart";
import { columns, labelEvery, weekTicks, type Columns } from "@/lib/trend-chart";
import { useElementWidth } from "@/lib/use-element-width";
import { cn } from "@/lib/utils";

// The frame of the Insights trend charts (docs/spec/11-ui-and-notifications.md, Insights): the chart's title, its
// headline figures, a legend, then the plot, drawn at its measured width (never stretched), with a column per UTC day
// that highlights under the pointer and a tooltip beside it, on the side with more room.

export type { Figure, LegendEntry } from "@/components/insights/trend-legend";

export type { TrendDrill } from "@/components/insights/chart-links";
/** A day's tooltip: its series rows (swatch, name, mono value), and a line under them. */
export interface TipContent {
  rows: readonly ChartTooltipRow[];
  footer?: ReactNode;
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
  renderPlot: (props: PlotProps<T>) => ReactNode;
  /** Drawn over the plot, outside its image, for marks of its own to click (a version line). */
  overlay?: (props: PlotProps<T>) => ReactNode;
  tooltip: (day: T) => TipContent;
  /** Beside the title, such as a switch between views of the chart. */
  controls?: ReactNode;
  /** The heading's level: 2 on a page, 3 in a panel. */
  level?: 2 | 3;
  /** Each day's column and the legend entries marked `drill` link to their runs; none: no links. */
  drill?: TrendDrill | undefined;
}

/** Horizontal gridlines at `ticks`, each labeled in the left gutter; the baseline solid, the others dotted. */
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
        className="fill-muted-foreground font-mono text-xs"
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
      className={cn("fill-foreground font-mono text-xs font-semibold", className)}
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
      className="fill-muted-foreground font-mono text-xs"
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

/** A link over each day's column, the plot's height, to that day's runs. */
function DayLinks({
  days,
  at,
  height,
  drill,
  onHover,
}: {
  days: readonly { day: string }[];
  at: Columns;
  height: number;
  drill: TrendDrill;
  onHover: (index: number) => void;
}) {
  return days.map((entry, index) => (
    <MarkLink
      key={entry.day}
      drill={drill.to(entry.day)}
      label={`${dayLabel(entry.day)}, ${drill.hint}`}
      style={{ left: at.x(index), width: at.slot, top: 0, height }}
      onPoint={() => {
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
  content,
  hint,
}: {
  at: Columns;
  index: number;
  count: number;
  title: string;
  content: TipContent;
  hint: string | undefined;
}) {
  const right = index < count / 2;
  return (
    <ChartTooltip
      title={title}
      rows={content.rows}
      footer={
        <>
          {content.footer}
          {hint && <ClickHint>Click: {hint}</ClickHint>}
        </>
      }
      style={right ? { left: at.x(index + 1) + 6 } : { right: at.width - at.x(index) + 6 }}
      className="top-0"
    />
  );
}

function Plot<T extends { day: string }>(props: TrendChartProps<T>) {
  const { days, height } = props;
  const [ref, measured] = useElementWidth();
  const [hovered, setHovered] = useState<number | null>(null);
  const at = columns(measured || WIDTH, days.length, props.gutters);
  const day = hovered === null ? undefined : days[hovered];
  return (
    <div
      ref={ref as RefObject<HTMLDivElement>}
      className="relative min-w-0"
      onMouseLeave={() => {
        setHovered(null);
      }}
    >
      <svg
        role="img"
        aria-label={props.summary}
        viewBox={`0 0 ${String(at.width)} ${String(height)}`}
        height={height}
        className="block w-full overflow-visible"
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
        {props.renderPlot({ days, hovered, at })}
        <DateTicks days={days} at={at} y={height - 2} />
        <HitColumns days={days} at={at} height={height} onHover={setHovered} />
      </svg>
      {props.drill && (
        <DayLinks
          days={days}
          at={at}
          height={height - 16}
          drill={props.drill}
          onHover={setHovered}
        />
      )}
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
        <Tooltip
          at={at}
          index={hovered}
          count={days.length}
          title={dayTitle(day.day)}
          content={props.tooltip(day)}
          hint={props.drill?.hint}
        />
      )}
    </div>
  );
}

export function TrendChart<T extends { day: string }>(props: TrendChartProps<T>) {
  return (
    <section aria-labelledby={props.id} className="flex min-w-0 flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Heading id={props.id} level={props.level === 3 ? "subsection" : "section"}>
          {props.title}
        </Heading>
        {props.controls}
      </div>
      {props.figures.length > 0 && <Figures title={props.title} figures={props.figures} />}
      <Legend title={props.title} entries={props.legend} drill={props.drill?.to()} />
      <Plot {...props} />
    </section>
  );
}
