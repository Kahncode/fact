import { useState, type RefObject } from "react";

import type { Schemas } from "@/api/client";
import { YGrid } from "@/components/insights/trend-frame";
import { Legend } from "@/components/insights/trend-legend";
import type { SpreadFormat } from "@/components/insights/spread-format";
import { Heading } from "@/components/ui/heading";
import { ChartTooltip } from "@/components/ui/tooltip";
import { WIDTH } from "@/lib/day-chart";
import { shortVersion, type TimelineMark } from "@/lib/improve";
import { columns, type Columns } from "@/lib/trend-chart";
import { useElementWidth } from "@/lib/use-element-width";

// A benchmark task's measure over its points (docs/spec/21-experiments-and-benchmarks.md, Benchmarks: a task's
// timeline): one column per point, oldest first, the median of its runs as the line to read over a soft band from
// its lowest to its highest run, and a dashed line labelled with what changed before a point (a config version, a fact
// version, a harness version or a served model). Drawn as Insights' spread charts are (`insights/spread-chart.tsx`):
// `sage-ink` over `sage/40`, at the plot's measured width, a tooltip beside the hovered point.

type Point = Schemas["PointOut"];
type Spread = Schemas["PointSpread"];

const LABEL_ROW = 14; // a mark label's line
const TOP = 8 + 2 * LABEL_ROW; // room for the marks' labels, on two rows when two would overlap
const CHAR = 6.5; // a label character's width at 12 px, to tell when two labels would overlap
const PLOT = 150;
const BASE = TOP + PLOT;
const HEIGHT = BASE + 22; // the date labels under the axis

const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });

/** Each mark's label row: the lower one unless the label before on it would reach this mark. */
function labelRows(marks: readonly TimelineMark[], at: Columns): number[] {
  const ends = [-Infinity, -Infinity];
  return marks.map((mark) => {
    const x = at.x(mark.index);
    const row = x > (ends[0] ?? -Infinity) ? 0 : 1;
    ends[row] = x + 8 + mark.label.length * CHAR;
    return row;
  });
}

function Marks({ marks, at }: { marks: readonly TimelineMark[]; at: Columns }) {
  const rows = labelRows(marks, at);
  return marks.map((mark, n) => {
    const x = at.x(mark.index);
    const y = TOP - 10 - (rows[n] ?? 0) * LABEL_ROW;
    return (
      <g key={mark.index}>
        <line
          x1={x}
          x2={x}
          y1={y + 4}
          y2={BASE}
          strokeDasharray="3 3"
          className="stroke-muted-foreground"
        />
        <text x={x + 4} y={y} className="fill-muted-foreground text-xs">
          {mark.label}
        </text>
      </g>
    );
  });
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
  const upper = shown.map(
    ({ spread, index }) => `${String(at.cx(index))},${String(y(spread.high))}`,
  );
  const lower = [...shown]
    .reverse()
    .map(({ spread, index }) => `${String(at.cx(index))},${String(y(spread.low))}`);
  return (
    <>
      {shown.length > 1 && (
        <polygon points={[...upper, ...lower].join(" ")} className="fill-sage/40" />
      )}
      <polyline
        points={shown
          .map(({ spread, index }) => `${String(at.cx(index))},${String(y(spread.median))}`)
          .join(" ")}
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

function Dates({ points, at }: { points: readonly Point[]; at: Columns }) {
  const last = points.length - 1;
  const shown = [...new Set([0, Math.floor(last / 2), last])].filter((index) => index >= 0);
  return shown.map((index) => (
    <text
      key={index}
      x={at.cx(index)}
      y={HEIGHT - 4}
      textAnchor="middle"
      className="fill-muted-foreground font-mono text-xs"
    >
      {dateFormat.format(new Date(points[index]?.created_at ?? ""))}
    </text>
  ));
}

function Tip({
  point,
  spread,
  index,
  count,
  at,
  format,
}: {
  point: Point;
  count: number;
  spread: Spread | null;
  index: number;
  at: Columns;
  format: SpreadFormat;
}) {
  const right = index < count / 2;
  return (
    <ChartTooltip
      title={`config ${shortVersion(point.config_version)} · fact ${point.fact_version}`}
      rows={[
        {
          key: "median",
          swatch: "bg-sage-ink",
          label: "Median",
          value: spread ? format.value(spread.median) : "—",
        },
        {
          key: "spread",
          swatch: "bg-sage/40",
          label: "Lowest to highest",
          value: spread ? `${format.value(spread.low)} – ${format.value(spread.high)}` : "—",
        },
        { key: "runs", label: "Runs", value: point.runs },
      ]}
      style={right ? { left: at.x(index + 1) + 6 } : { right: at.width - at.x(index) + 6 }}
      className="top-0"
    />
  );
}

export function PointsChart({
  id,
  title,
  points,
  measure,
  marks,
  format,
}: {
  id: string;
  title: string;
  points: readonly Point[];
  measure: "cost_usd" | "machine_seconds";
  marks: readonly TimelineMark[];
  format: SpreadFormat;
}) {
  const [ref, measured] = useElementWidth();
  const [hovered, setHovered] = useState<number | null>(null);
  const spreads = points.map((point) => point[measure] ?? null);
  const at = columns(measured || WIDTH, points.length, { left: 44, right: 16 });
  const scale = format.scale(Math.max(0, ...spreads.map((spread) => spread?.high ?? 0)));
  const y = (value: number) => BASE - (value / scale.top) * PLOT;
  const latest = spreads.findLast((spread) => spread !== null);
  const hoveredPoint = hovered === null ? undefined : points[hovered];
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-3">
      <div className="flex flex-wrap items-baseline gap-2">
        <Heading id={id} level="subsection">
          {title}
        </Heading>
        <span className="text-xs text-muted-foreground">median of each point</span>
      </div>
      <Legend
        title={title}
        drill={undefined}
        entries={[
          {
            label: `Median${latest ? ` ${format.value(latest.median)}` : ""}`,
            mark: "line",
            color: "border-sage-ink",
          },
          { label: "Lowest to highest run", mark: "area", color: "bg-sage" },
          {
            label: "A change: config, fact, harness, model",
            mark: "line",
            color: "border-muted-foreground border-dashed",
          },
        ]}
      />
      <div
        ref={ref as RefObject<HTMLDivElement>}
        className="relative min-w-0"
        onMouseLeave={() => {
          setHovered(null);
        }}
      >
        <svg
          role="img"
          aria-label={`${title}: the median of each of ${String(points.length)} points`}
          viewBox={`0 0 ${String(at.width)} ${String(HEIGHT)}`}
          height={HEIGHT}
          className="block w-full overflow-visible"
        >
          <YGrid at={at} ticks={scale.ticks} y={y} format={scale.format} />
          <Marks marks={marks} at={at} />
          <Series spreads={spreads} at={at} y={y} />
          <Dates points={points} at={at} />
          {points.map((point, index) => (
            <rect
              key={point.id}
              x={at.x(index)}
              y={0}
              width={at.slot}
              height={BASE}
              fill="transparent"
              onMouseEnter={() => {
                setHovered(index);
              }}
            />
          ))}
        </svg>
        {hoveredPoint && hovered !== null && (
          <Tip
            point={hoveredPoint}
            spread={spreads[hovered] ?? null}
            index={hovered}
            count={points.length}
            at={at}
            format={format}
          />
        )}
      </div>
    </section>
  );
}
