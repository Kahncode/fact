import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import { EndLabel, TrendChart, YGrid, type PlotProps } from "@/components/insights/trend-frame";
import { topRounded } from "@/lib/day-chart";
import { bottomRounded, niceScale, stepLine, type Columns } from "@/lib/trend-chart";

// Human actions per day (docs/spec/11-ui-and-notifications.md, Insights): what waits on a person at each day's end
// is the main plot, a step area; under it a strip of the day's flow, opened rising from its zero line and resolved
// hanging below it, so direction as well as color tells them apart. Each has its own scale; they share the columns.

type DayActions = Schemas["DayActions"];

const TOP = 8;
const BACKLOG = 120;
const BASE = TOP + BACKLOG;
const HALF = 30; // the flow strip's height on each side of its zero line
const ZERO = BASE + 30 + HALF;
const HEIGHT = ZERO + HALF + 30;

const OPENED = { fill: "fill-chart-opened", swatch: "bg-chart-opened" };
const RESOLVED = { fill: "fill-chart-resolved", swatch: "bg-chart-resolved" };

function Backlog({ days, at }: { days: readonly DayActions[]; at: Columns }) {
  const values = days.map((day) => day.outstanding);
  const { top, ticks } = niceScale(Math.max(0, ...values), true);
  const y = (value: number) => BASE - (value / top) * BACKLOG;
  const line = stepLine(values, at, y);
  const now = values.at(-1) ?? 0;
  return (
    <>
      <YGrid at={at} ticks={ticks} y={y} format={String} />
      <path d={`${line} V ${String(BASE)} H ${String(at.x(0))} Z`} className="fill-foreground/10" />
      <path
        d={line}
        fill="none"
        className="stroke-foreground"
        strokeWidth={2}
        strokeLinejoin="round"
      />
      <EndLabel at={at} y={y(now)}>
        {now}
      </EndLabel>
    </>
  );
}

/** The flow strip's title, its scale either side of the zero line, and which side is which. */
function FlowAxis({ at, largest }: { at: Columns; largest: number }) {
  return (
    <>
      <text x={at.left} y={BASE + 22} className="fill-foreground text-xs font-semibold">
        Opened and resolved
      </text>
      <text
        x={at.left - 8}
        y={ZERO - HALF + 4}
        textAnchor="end"
        className="fill-muted-foreground font-mono text-xs"
      >
        {largest}
      </text>
      <text
        x={at.left - 8}
        y={ZERO + HALF + 4}
        textAnchor="end"
        className="fill-muted-foreground font-mono text-xs"
      >
        {largest}
      </text>
      <EndLabel at={at} y={ZERO - HALF + 4} className="fill-chart-opened">
        in
      </EndLabel>
      <EndLabel at={at} y={ZERO + HALF - 4} className="fill-chart-resolved">
        out
      </EndLabel>
    </>
  );
}

function Flow({ days, hovered, at }: PlotProps<DayActions>) {
  const largest = Math.max(1, ...days.flatMap((day) => [day.opened, day.resolved]));
  const height = (value: number) => (value / largest) * HALF;
  const width = Math.max(3, Math.min(at.slot - 4, 18));
  return (
    <>
      <FlowAxis at={at} largest={largest} />
      {days.map((day, index) => {
        const x = at.cx(index) - width / 2;
        const dim = hovered !== null && hovered !== index ? 0.5 : 1;
        return (
          <g key={day.day} opacity={dim}>
            {day.opened > 0 && (
              <path
                d={topRounded(x, ZERO - 1 - height(day.opened), width, height(day.opened))}
                className={OPENED.fill}
              />
            )}
            {day.resolved > 0 && (
              <path
                d={bottomRounded(x, ZERO + 1, width, height(day.resolved))}
                className={RESOLVED.fill}
              />
            )}
          </g>
        );
      })}
      <line x1={at.left} x2={at.right} y1={ZERO} y2={ZERO} className="stroke-muted-foreground" />
    </>
  );
}

export function ActionsChart({ days }: { days: readonly DayActions[] }) {
  const opened = days.reduce((sum, day) => sum + day.opened, 0);
  const resolved = days.reduce((sum, day) => sum + day.resolved, 0);
  const now = days.at(-1)?.outstanding ?? 0;
  return (
    <TrendChart
      title="Human actions per day"
      id="human-actions-per-day"
      summary={`Human actions per day: ${String(opened)} opened, ${String(resolved)} resolved, ${String(now)} outstanding`}
      days={days}
      figures={[
        { label: "Waiting for you now", value: <CompactNumber value={now} /> },
        { label: "Opened", value: <CompactNumber value={opened} /> },
        { label: "Resolved", value: <CompactNumber value={resolved} /> },
      ]}
      legend={[
        { label: "Waiting at day's end", mark: "area", color: "bg-foreground" },
        { label: "Opened", mark: "bar", color: OPENED.swatch },
        { label: "Resolved", mark: "bar", color: RESOLVED.swatch },
      ]}
      height={HEIGHT}
      gutters={{ left: 36, right: 40 }}
      renderPlot={(props) => (
        <>
          <Backlog days={props.days} at={props.at} />
          <Flow {...props} />
        </>
      )}
      tooltip={(day) => ({
        rows: [
          { key: "opened", swatch: OPENED.swatch, label: "Opened", value: day.opened },
          { key: "resolved", swatch: RESOLVED.swatch, label: "Resolved", value: day.resolved },
          {
            key: "outstanding",
            swatch: "bg-foreground",
            label: "Waiting at day's end",
            value: day.outstanding,
          },
        ],
      })}
    />
  );
}
