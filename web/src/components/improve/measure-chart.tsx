import { useState, type RefObject } from "react";

import type { Schemas } from "@/api/client";
import { YGrid } from "@/components/insights/trend-frame";
import { Change } from "@/components/improve/change";
import type { Measure } from "@/components/improve/measures";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";
import { ChartTooltip, type ChartTooltipRow } from "@/components/ui/tooltip";
import { changesText, type HistoryEntry } from "@/lib/benchmark-history";
import { WIDTH } from "@/lib/day-chart";
import { change } from "@/lib/improve";
import { useNarrow } from "@/lib/narrow";
import { columns, type Columns } from "@/lib/trend-chart";
import { useElementWidth } from "@/lib/use-element-width";

// One measure of a benchmark task over its history (docs/spec/benchmarks.md, The Benchmarks view), the same card for
// every measure: its newest value and its change, then a column per version of what ran, oldest first: the median of its
// runs as the line to read, over a soft band from its lowest to its highest run, and the number of what changed before
// it, as the History under the charts numbers it. Drawn as Insights' spread charts are (`insights/spread-chart.tsx`):
// `sage-ink` over `sage/40`, at the plot's measured width, a tooltip beside the hovered column.

type Spread = Schemas["PointSpread"];

const GUTTERS = { left: 44, right: 12 };
const MARK_ROW = 18; // the numbers' line over the plot
const MARK_PX = 16; // a number's room, or none is drawn
const DATE_ROW = 20;

const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });

/** The plot's rows: the numbers over it (none on a narrow window), then the plot, then the dates. */
function sizes(narrow: boolean) {
  const top = narrow ? 8 : MARK_ROW + 4;
  const base = top + (narrow ? 60 : 84);
  return { top, base, height: base + DATE_ROW };
}

/** The gridlines a small plot has room for, evenly apart: every one up to four, else every second or the ends. */
function fewTicks(ticks: number[]): number[] {
  if (ticks.length <= 4) return ticks;
  return ticks.length % 2 === 1
    ? ticks.filter((_, index) => index % 2 === 0)
    : [ticks[0] ?? 0, ticks.at(-1) ?? 0];
}

function Marks({
  entries,
  at,
  base,
}: {
  entries: readonly HistoryEntry[];
  at: Columns;
  base: number;
}) {
  if (at.slot < MARK_PX) return null;
  return entries.map(
    ({ number, point }, index) =>
      number !== undefined && (
        <g key={point.id}>
          <line
            x1={at.cx(index)}
            x2={at.cx(index)}
            y1={MARK_ROW}
            y2={base}
            strokeDasharray="2 3"
            className="stroke-line"
          />
          <text
            x={at.cx(index)}
            y={MARK_ROW - 5}
            textAnchor="middle"
            className="fill-muted-foreground font-mono text-xs"
          >
            {number}
          </text>
        </g>
      ),
  );
}

function Series({
  spreads,
  at,
  y,
}: {
  spreads: readonly (Spread | null)[];
  at: Columns;
  y: (value: number) => number;
}) {
  const shown = spreads.flatMap((spread, index) => (spread ? [{ spread, index }] : []));
  const place = (index: number, value: number) => `${String(at.cx(index))},${String(y(value))}`;
  const upper = shown.map(({ spread, index }) => place(index, spread.high));
  const lower = [...shown].reverse().map(({ spread, index }) => place(index, spread.low));
  return (
    <>
      {shown.length > 1 && (
        <polygon points={[...upper, ...lower].join(" ")} className="fill-sage/40" />
      )}
      <polyline
        points={shown.map(({ spread, index }) => place(index, spread.median)).join(" ")}
        fill="none"
        className="stroke-sage-ink"
        strokeWidth={2}
        strokeLinejoin="round"
      />
      {shown.map(({ spread, index }) => (
        <circle
          key={index}
          cx={at.cx(index)}
          cy={y(spread.median)}
          r={3}
          className="fill-sage-ink"
        />
      ))}
    </>
  );
}

/** The first and the last date, and the middle one when there is room. */
function Dates({ entries, at, y }: { entries: readonly HistoryEntry[]; at: Columns; y: number }) {
  const last = entries.length - 1;
  const wide = at.right - at.left > 260;
  const shown = new Set(wide ? [0, Math.floor(last / 2), last] : [0, last]);
  return [...shown].map((index) => (
    <text
      key={index}
      x={last === 0 ? at.cx(0) : index === 0 ? at.left : index === last ? at.right : at.cx(index)}
      y={y}
      textAnchor={last === 0 ? "middle" : index === 0 ? "start" : index === last ? "end" : "middle"}
      className="fill-muted-foreground font-mono text-xs"
    >
      {dateFormat.format(new Date(entries[index]?.point.created_at ?? ""))}
    </text>
  ));
}

function tipRows(entry: HistoryEntry, measure: Measure): ChartTooltipRow[] {
  const { value } = measure.format;
  const spread = measure.spread(entry.point);
  if (!spread) return [{ key: "median", label: "Median", value: "—" }];
  if (measure.id === "succeeded")
    return [{ key: "median", label: "Succeeded", value: countOf(entry) }];
  return [
    { key: "median", swatch: "bg-sage-ink", label: "Median", value: value(spread.median) },
    {
      key: "spread",
      swatch: "bg-sage/40",
      label: "Lowest to highest",
      value: `${value(spread.low)} – ${value(spread.high)}`,
    },
    { key: "runs", label: "Runs", value: spread.count },
  ];
}

const countOf = ({ point }: HistoryEntry) => `${String(point.succeeded)} of ${String(point.runs)}`;

function Plot({ entries, measure }: { entries: readonly HistoryEntry[]; measure: Measure }) {
  const [ref, measured] = useElementWidth();
  const [hovered, setHovered] = useState<number | null>(null);
  const narrow = useNarrow();
  const { top, base, height } = sizes(narrow);
  const spreads = entries.map((entry) => measure.spread(entry.point));
  const at = columns(measured || WIDTH, entries.length, GUTTERS);
  const scale = measure.format.scale(Math.max(0, ...spreads.map((spread) => spread?.high ?? 0)));
  const y = (value: number) => base - (value / scale.top) * (base - top);
  const values = spreads.flatMap((spread) => (spread ? [measure.format.value(spread.median)] : []));
  const entry = hovered === null ? undefined : entries[hovered];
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
        aria-label={`${measure.label}, oldest first: ${values.join(", ")}`}
        viewBox={`0 0 ${String(at.width)} ${String(height)}`}
        height={height}
        className="block w-full overflow-visible"
      >
        <YGrid at={at} ticks={fewTicks(scale.ticks)} y={y} format={scale.format} />
        {!narrow && <Marks entries={entries} at={at} base={base} />}
        <Series spreads={spreads} at={at} y={y} />
        <Dates entries={entries} at={at} y={height - 4} />
        {entries.map(({ point }, index) => (
          <rect
            key={point.id}
            x={at.x(index)}
            y={0}
            width={at.slot}
            height={base}
            fill="transparent"
            onMouseEnter={() => {
              setHovered(index);
            }}
          />
        ))}
      </svg>
      {/* no room for it on a narrow window: the history under the charts has the numbers */}
      {entry && hovered !== null && !narrow && (
        <ChartTooltip
          title={changesText(entry.changes)}
          rows={tipRows(entry, measure)}
          style={
            hovered < entries.length / 2
              ? { left: at.x(hovered + 1) + 6 }
              : { right: at.width - at.x(hovered) + 6 }
          }
          className="top-0"
        />
      )}
    </div>
  );
}

export function MeasureChart({
  entries,
  measure,
}: {
  /** The task's timeline, oldest first. */
  entries: readonly HistoryEntry[];
  measure: Measure;
}) {
  const known = entries.filter((entry) => measure.spread(entry.point));
  const last = known.at(-1);
  if (!last) return null;
  const median = (entry: HistoryEntry | undefined) => entry && measure.spread(entry.point)?.median;
  const id = `measure-${measure.id}`;
  return (
    <Surface padding="compact" className="min-w-0">
      <section aria-labelledby={id} className="flex flex-col gap-1">
        <Heading id={id} level="label">
          {measure.label}
        </Heading>
        <p className="flex flex-wrap items-baseline gap-x-2">
          <span className="font-mono text-lg font-bold">
            {measure.id === "succeeded" ? countOf(last) : measure.format.value(median(last) ?? 0)}
          </span>
          {measure.id !== "succeeded" && (
            <Change fraction={change(median(known.at(-2)), median(last))} better={measure.better} />
          )}
        </p>
        <Plot entries={entries} measure={measure} />
      </section>
    </Surface>
  );
}
