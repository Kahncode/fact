import { useState, type RefObject } from "react";

import type { SpreadFormat } from "@/components/insights/spread-format";
import type { SpreadColumn } from "@/components/improve/spread-column";
import { YGrid } from "@/components/insights/trend-frame";
import { ChartTooltip } from "@/components/ui/tooltip";
import { WIDTH } from "@/lib/day-chart";
import { useNarrow } from "@/lib/narrow";
import { columns, type Columns } from "@/lib/trend-chart";
import { useElementWidth } from "@/lib/use-element-width";

// The Improve tab's median and band plot: a benchmark task's measure over its versions (`measure-chart.tsx`), a score
// over the weeks (`score-chart.tsx`). A column each, oldest first: the median as the line to read, over a soft band from
// the lowest to the highest run. Drawn as Insights' spread charts are (`insights/spread-chart.tsx`): `sage-ink` over
// `sage/40`, at the plot's measured width, a tooltip beside the hovered column.

const GUTTERS = { left: 44, right: 12 };
const MARK_ROW = 18; // the numbers' line over the plot
const MARK_PX = 16; // a number's room, or none is drawn
const DATE_ROW = 20;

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

function Marks({ shown, at, base }: { shown: readonly SpreadColumn[]; at: Columns; base: number }) {
  if (at.slot < MARK_PX) return null;
  return shown.map(
    ({ key, mark }, index) =>
      mark !== undefined && (
        <g key={key}>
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
            {mark}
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
  spreads: readonly SpreadColumn["spread"][];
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
function Dates({ of, at, y }: { of: readonly SpreadColumn[]; at: Columns; y: number }) {
  const last = of.length - 1;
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
      {of[index]?.date}
    </text>
  ));
}

/** The plot of `shown`, a column each, oldest first; `label` is what it measures, in its accessible name. */
export function SpreadPlot({
  shown,
  label,
  format,
}: {
  shown: readonly SpreadColumn[];
  label: string;
  format: SpreadFormat;
}) {
  const [ref, measured] = useElementWidth();
  const [hovered, setHovered] = useState<number | null>(null);
  const narrow = useNarrow();
  const { top, base, height } = sizes(narrow);
  const spreads = shown.map((column) => column.spread);
  const at = columns(measured || WIDTH, shown.length, GUTTERS);
  const scale = format.scale(Math.max(0, ...spreads.map((spread) => spread?.high ?? 0)));
  const y = (value: number) => base - (value / scale.top) * (base - top);
  const values = spreads.flatMap((spread) => (spread ? [format.value(spread.median)] : []));
  const column = hovered === null ? undefined : shown[hovered];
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
        aria-label={`${label}, oldest first: ${values.join(", ")}`}
        viewBox={`0 0 ${String(at.width)} ${String(height)}`}
        height={height}
        className="block w-full overflow-visible"
      >
        <YGrid at={at} ticks={fewTicks(scale.ticks)} y={y} format={scale.format} />
        {!narrow && <Marks shown={shown} at={at} base={base} />}
        <Series spreads={spreads} at={at} y={y} />
        <Dates of={shown} at={at} y={height - 4} />
        {shown.map(({ key }, index) => (
          <rect
            key={key}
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
      {/* no room for it on a narrow window: what is under the chart has the numbers */}
      {column && hovered !== null && !narrow && (
        <ChartTooltip
          title={column.title}
          rows={column.rows}
          style={
            hovered < shown.length / 2
              ? { left: at.x(hovered + 1) + 6 }
              : { right: at.width - at.x(hovered) + 6 }
          }
          className="top-0"
        />
      )}
    </div>
  );
}
