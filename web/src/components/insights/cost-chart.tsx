import type { Schemas } from "@/api/client";
import {
  EndLabel,
  TrendChart,
  YGrid,
  type Figure,
  type LegendEntry,
  type PlotProps,
  type TipContent,
} from "@/components/insights/trend-frame";
import { CompactNumber } from "@/components/compact-number";
import { formatUsdTick } from "@/components/insights/spread-format";
import { dayLabel } from "@/lib/day-chart";
import type { DrillScope } from "@/lib/drill";
import { formatUsd } from "@/lib/format";
import { formatCost } from "@/lib/insights";
import { niceScale, rollingAverage } from "@/lib/trend-chart";

// Cost per day (docs/spec/ui-insights.md, Insights): the known cost of each day's steps as a soft area,
// its 7-day average as the line to read, and a ring under the axis on each day with steps that reported no cost
// (unknown, never 0), in a lane of its own so it never covers the data. With a scope, a day's column opens that day's
// runs, the most expensive first, and the Daily cost legend entry the window's.

type DayCost = Schemas["DayCost"] & { average: number };

const TOP = 8;
const PLOT = 150;
const BASE = TOP + PLOT;
const LANE = BASE + 12; // the unknown-cost rings
const HEIGHT = LANE + 26;

function steps(count: number): string {
  return `${String(count)} ${count === 1 ? "step" : "steps"}`;
}

interface CostPlotProps extends PlotProps<DayCost> {
  y: (value: number) => number;
}

/** The daily cost as a soft area under a thin line, and its 7-day average as the line to read. */
function Lines({ days, at, y }: CostPlotProps) {
  const daily = days.map(
    (day, index) => `${String(at.cx(index))},${String(y(Number(day.cost_usd)))}`,
  );
  const average = days.map((day, index) => `${String(at.cx(index))},${String(y(day.average))}`);
  const first = at.cx(0);
  const last = at.cx(days.length - 1);
  return (
    <>
      <path
        d={`M ${String(first)} ${String(BASE)} L ${daily.join(" L ")} L ${String(last)} ${String(BASE)} Z`}
        className="fill-sage/40"
      />
      <polyline points={daily.join(" ")} fill="none" className="stroke-sage" strokeWidth={1} />
      <polyline
        points={average.join(" ")}
        fill="none"
        className="stroke-sage-ink"
        strokeWidth={2.5}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </>
  );
}

/** A ring in the lane under the axis on each day with steps that reported no cost. */
function UnknownRings({ days, at }: CostPlotProps) {
  return days.map(
    (day, index) =>
      day.cost_unknown_steps > 0 && (
        <circle
          key={day.day}
          cx={at.cx(index)}
          cy={LANE}
          r={3.5}
          strokeWidth={2}
          className="fill-card stroke-status-waiting"
        />
      ),
  );
}

/** The hovered day's crosshair and points; at rest, the last day's average, labeled. */
function Cursor({ days, hovered, at, y }: CostPlotProps) {
  const marked = hovered ?? days.length - 1;
  const point = days[marked];
  if (!point) return null;
  return (
    <>
      {hovered !== null && (
        <>
          <line
            x1={at.cx(hovered)}
            x2={at.cx(hovered)}
            y1={TOP}
            y2={BASE}
            className="stroke-muted-foreground"
          />
          <circle
            cx={at.cx(marked)}
            cy={y(Number(point.cost_usd))}
            r={4}
            strokeWidth={2}
            className="fill-sage stroke-card"
          />
        </>
      )}
      <circle
        cx={at.cx(marked)}
        cy={y(point.average)}
        r={4.5}
        strokeWidth={2}
        className="fill-sage-ink stroke-card"
      />
      {hovered === null && (
        <EndLabel at={at} y={y(point.average)}>
          {formatUsd(point.average)}
        </EndLabel>
      )}
    </>
  );
}

function CostPlot(props: PlotProps<DayCost>) {
  const { top, ticks } = niceScale(Math.max(0, ...props.days.map((day) => Number(day.cost_usd))));
  const y = (value: number) => BASE - (value / top) * PLOT;
  return (
    <>
      <YGrid at={props.at} ticks={ticks} y={y} format={formatUsdTick} />
      <Lines {...props} y={y} />
      <UnknownRings {...props} y={y} />
      <Cursor {...props} y={y} />
    </>
  );
}

function figures(days: readonly DayCost[], total: number, unknown: number): Figure[] {
  const peak = days.reduce<DayCost | undefined>(
    (best, day) => (best && Number(best.cost_usd) >= Number(day.cost_usd) ? best : day),
    undefined,
  );
  return [
    {
      label: `Over ${String(days.length)} days`,
      value: <CompactNumber value={total} usd suffix={unknown > 0 ? "+" : ""} />,
      ...(unknown > 0 && { note: `${steps(unknown)} reported no cost` }),
    },
    {
      label: "Average per day",
      value: <CompactNumber value={total / Math.max(1, days.length)} usd />,
    },
    ...(peak && Number(peak.cost_usd) > 0
      ? [
          {
            label: `Peak, ${dayLabel(peak.day)}`,
            value: <CompactNumber value={peak.cost_usd} usd />,
          },
        ]
      : []),
  ];
}

function legend(unknown: number): LegendEntry[] {
  return [
    { label: "Daily cost", mark: "area", color: "bg-sage", drill: true },
    { label: "7-day average", mark: "line", color: "border-sage-ink" },
    ...(unknown > 0
      ? [
          {
            label: "No cost reported",
            mark: "ring" as const,
            color: "border-status-waiting",
          },
        ]
      : []),
  ];
}

function tip(day: DayCost): TipContent {
  return {
    rows: [
      { key: "cost", swatch: "bg-sage", label: "Cost", value: formatUsd(day.cost_usd) },
      {
        key: "average",
        swatch: "bg-sage-ink",
        label: "7-day average",
        value: formatUsd(day.average),
      },
      { key: "runs", label: "Runs", value: day.runs },
      ...(day.cost_unknown_steps > 0
        ? [
            {
              key: "unknown",
              swatch: "bg-status-waiting",
              label: "No cost reported",
              value: steps(day.cost_unknown_steps),
            },
          ]
        : []),
    ],
  };
}

export function CostChart({
  days: costDays,
  scope,
}: {
  days: readonly Schemas["DayCost"][];
  scope?: DrillScope | undefined;
}) {
  const averages = rollingAverage(costDays.map((day) => Number(day.cost_usd)));
  const days = costDays.map((day, index) => ({ ...day, average: averages[index] ?? 0 }));
  const total = days.reduce((sum, day) => sum + Number(day.cost_usd), 0);
  const unknown = days.reduce((sum, day) => sum + day.cost_unknown_steps, 0);
  return (
    <TrendChart
      title="Cost per day"
      id="cost-per-day"
      summary={`Cost per day: ${formatCost(String(total), unknown)} over ${String(days.length)} days`}
      days={days}
      figures={figures(days, total, unknown)}
      legend={legend(unknown)}
      height={HEIGHT}
      gutters={{ left: 56, right: 64 }}
      renderPlot={(props) => <CostPlot {...props} />}
      tooltip={tip}
      drill={
        scope && {
          to: (day) => ({
            ...scope,
            filter: { ...(day ? { cost_day: day } : { range_time: "cost" }), sort: "cost" },
          }),
          hint: "most expensive runs first",
        }
      }
    />
  );
}
