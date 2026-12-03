import { useId, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import {
  TrendChart,
  YGrid,
  type LegendEntry,
  type PlotProps,
  type TipContent,
  type TrendDrill,
} from "@/components/insights/trend-frame";
import { VersionMark } from "@/components/insights/version-mark";
import { formatDuration } from "@/lib/format";
import { niceScale } from "@/lib/trend-chart";
import type { VersionLine } from "@/lib/workflow-versions";

// A time per day (docs/spec/11-ui-and-notifications.md, Workflow dashboard): the daily median as the line to read, over
// a soft band where half of the day's runs fall (25th to 75th percentile); a day without a run leaves a gap (a lone day
// is a dot over a short band). A dashed line labeled `v<n>` marks the day each version first ran, a click on it picks
// that version. With a version picked, its days keep full color and are marked under the axis, the others fade.

type Spread = Schemas["Spread"];

export interface SpreadDay {
  day: string;
  spread: Spread | null;
  runs?: number; // the runs the day counts, when known
}

const TOP = 20; // room for the version labels
const PLOT = 150;
const BASE = TOP + PLOT;
const LANE = BASE + 8; // the picked version's days
const HEIGHT = LANE + 26;

const UNITS = [
  { seconds: 86_400, suffix: "d" },
  { seconds: 3600, suffix: "h" },
  { seconds: 60, suffix: "m" },
  { seconds: 1, suffix: "s" },
];

/** A y scale in the largest unit the top reaches, so its gridlines read "2h", "4h" rather than "7200s". */
function durationScale(largest: number) {
  const unit = UNITS.find((candidate) => largest >= candidate.seconds) ?? {
    seconds: 60,
    suffix: "m",
  };
  const { top, ticks } = niceScale(largest / unit.seconds);
  return {
    top: top * unit.seconds,
    ticks: ticks.map((tick) => tick * unit.seconds),
    format: (value: number) =>
      `${String(Math.round((value / unit.seconds) * 10) / 10)}${unit.suffix}`,
  };
}

/** The runs of consecutive days with a spread, as their day indexes. */
function segments(days: readonly SpreadDay[]): number[][] {
  const found: number[][] = [];
  let current: number[] = [];
  days.forEach((day, index) => {
    if (day.spread) {
      current.push(index);
    } else if (current.length > 0) {
      found.push(current);
      current = [];
    }
  });
  if (current.length > 0) found.push(current);
  return found;
}

interface Scaled extends PlotProps<SpreadDay> {
  y: (value: number) => number;
}

function Segment({ indexes, days, at, y }: Scaled & { indexes: number[] }) {
  const point = (index: number, key: keyof Spread) =>
    `${String(at.cx(index))},${String(y(days[index]?.spread?.[key] ?? 0))}`;
  const [only] = indexes;
  if (indexes.length === 1 && only !== undefined) {
    const spread = days[only]?.spread;
    if (!spread) return null;
    return (
      <>
        <rect
          x={at.cx(only) - 3}
          y={y(spread.p75)}
          width={6}
          height={Math.max(1, y(spread.p25) - y(spread.p75))}
          rx={2}
          className="fill-sage/40"
        />
        <circle cx={at.cx(only)} cy={y(spread.median)} r={3.5} className="fill-sage-ink" />
      </>
    );
  }
  const upper = indexes.map((index) => point(index, "p75"));
  const lower = [...indexes].reverse().map((index) => point(index, "p25"));
  return (
    <>
      <polygon points={[...upper, ...lower].join(" ")} className="fill-sage/40" />
      <polyline
        points={indexes.map((index) => point(index, "median")).join(" ")}
        fill="none"
        className="stroke-sage-ink"
        strokeWidth={2}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </>
  );
}

function Marks(props: Scaled) {
  return segments(props.days).map((indexes) => (
    <Segment key={indexes[0]} {...props} indexes={indexes} />
  ));
}

/** The marks, faded outside the highlighted days and drawn again in full color clipped to them. */
function Highlighted({ highlight, ...props }: Scaled & { highlight: (day: string) => boolean }) {
  const clip = useId();
  const shown = props.days.flatMap((day, index) => (highlight(day.day) ? [index] : []));
  return (
    <>
      <clipPath id={clip}>
        {shown.map((index) => (
          <rect key={index} x={props.at.x(index)} y={0} width={props.at.slot} height={LANE} />
        ))}
      </clipPath>
      <g opacity={0.3}>
        <Marks {...props} />
      </g>
      <g clipPath={`url(#${clip})`}>
        <Marks {...props} />
      </g>
      {shown.map((index) => (
        <rect
          key={index}
          x={props.at.x(index) + 1}
          y={LANE}
          width={Math.max(1, props.at.slot - 2)}
          height={3}
          rx={1.5}
          className="fill-sage-ink"
        />
      ))}
    </>
  );
}

function Cursor({ days, hovered, at, y }: Scaled) {
  const spread = hovered === null ? null : days[hovered]?.spread;
  if (hovered === null || !spread) return null;
  return (
    <>
      <line
        x1={at.cx(hovered)}
        x2={at.cx(hovered)}
        y1={TOP}
        y2={BASE}
        className="stroke-muted-foreground"
      />
      <circle
        cx={at.cx(hovered)}
        cy={y(spread.median)}
        r={4.5}
        strokeWidth={2}
        className="fill-sage-ink stroke-card"
      />
    </>
  );
}

const LEGEND: LegendEntry[] = [
  { label: "Median", mark: "line", color: "border-sage-ink", drill: true },
  { label: "Half of the runs (25th to 75th percentile)", mark: "area", color: "bg-sage" },
];

function tip(day: SpreadDay): TipContent {
  if (!day.spread)
    return { rows: [], footer: <p className="text-muted-foreground">No run ended this day</p> };
  return {
    rows: [
      {
        key: "median",
        swatch: "bg-sage-ink",
        label: "Median",
        value: formatDuration(day.spread.median),
      },
      {
        key: "half",
        swatch: "bg-sage/40",
        label: "Half of the runs",
        value: `${formatDuration(day.spread.p25)} – ${formatDuration(day.spread.p75)}`,
      },
      ...(day.runs === undefined ? [] : [{ key: "runs", label: "Runs", value: day.runs }]),
    ],
  };
}

export function SpreadChart({
  title,
  id,
  days,
  versions,
  picked,
  highlight,
  onPickVersion,
  controls,
  level,
  drill,
}: {
  title: string;
  id: string;
  days: readonly SpreadDay[];
  versions: readonly VersionLine[];
  picked: number | undefined;
  /** The picked version's days; every day is in full color without one. */
  highlight: ((day: string) => boolean) | undefined;
  onPickVersion: ((version: number) => void) | undefined;
  controls?: ReactNode;
  level?: 2 | 3;
  /** A day's column and the Median legend entry link to their runs; none: no links. */
  drill?: TrendDrill | undefined;
}) {
  const scale = durationScale(Math.max(0, ...days.map((day) => day.spread?.p75 ?? 0)));
  const y = (value: number) => BASE - (value / scale.top) * PLOT;
  const empty = days.filter((day) => !day.spread).length;
  return (
    <TrendChart
      title={title}
      id={id}
      summary={`${title}: the median per day over ${String(days.length)} days, ${String(empty)} without a run`}
      days={days}
      figures={[]}
      legend={LEGEND}
      height={HEIGHT}
      gutters={{ left: 44, right: 16 }}
      controls={controls}
      level={level ?? 2}
      renderPlot={(props) => (
        <>
          <YGrid at={props.at} ticks={scale.ticks} y={y} format={scale.format} />
          {highlight ? (
            <Highlighted {...props} y={y} highlight={highlight} />
          ) : (
            <Marks {...props} y={y} />
          )}
          <Cursor {...props} y={y} />
        </>
      )}
      overlay={({ at }) =>
        versions.map((line) => (
          <VersionMark
            key={line.number}
            line={line}
            at={at}
            top={TOP}
            base={BASE}
            picked={line.number === picked}
            onPick={onPickVersion}
          />
        ))
      }
      tooltip={tip}
      drill={drill}
    />
  );
}
