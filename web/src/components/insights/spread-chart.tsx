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
import { DURATION, type SpreadFormat } from "@/components/insights/spread-format";
import type { VersionLine } from "@/lib/workflow-versions";

// A time per day (docs/spec/ui-insights.md, Workflow dashboard): the daily median as the line to read, over
// a soft band where half of the day's runs fall (25th to 75th percentile); a day without a run leaves a gap (a lone day
// is a dot over a short band). A dashed line labeled `v<n>` marks the day each version first ran, a click on it picks
// that version. With a version picked, its days keep full color and are marked under the axis, the others fade. What
// it measures is its `format` (durations by default, dollars for a cost); a day with runs of unknown cost (`unknown`,
// never counted as 0) gets a ring in a lane of its own under the axis, as on Cost per day.

type Spread = Schemas["Spread"];

export interface SpreadDay {
  day: string;
  spread: Spread | null;
  runs?: number; // the runs the day counts, when known
  unknown?: number; // the runs of unknown cost the spread leaves out
}

const TOP = 20; // room for the version labels
const PLOT = 150;
const BASE = TOP + PLOT;
const LANE = BASE + 8; // the picked version's days
const RINGS = LANE + 14; // the unknown-cost rings, under the picked version's days
const LABELS = 26; // the date labels

function runs(count: number): string {
  return `${String(count)} ${count === 1 ? "run" : "runs"}`;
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

/** A ring in the lane under the axis on each day with runs of unknown cost. */
function UnknownRings({ days, at }: Scaled) {
  return days.map(
    (day, index) =>
      (day.unknown ?? 0) > 0 && (
        <circle
          key={day.day}
          cx={at.cx(index)}
          cy={RINGS}
          r={3.5}
          strokeWidth={2}
          className="fill-card stroke-status-waiting"
        />
      ),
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

function legend(unknown: boolean): LegendEntry[] {
  return [
    { label: "Median", mark: "line", color: "border-sage-ink", drill: true },
    { label: "Half of the runs (25th to 75th percentile)", mark: "area", color: "bg-sage" },
    ...(unknown
      ? [{ label: "No cost reported", mark: "ring" as const, color: "border-status-waiting" }]
      : []),
  ];
}

function tip(day: SpreadDay, format: SpreadFormat): TipContent {
  const unknown = day.unknown
    ? [
        {
          key: "unknown",
          swatch: "bg-status-waiting",
          label: "No cost reported",
          value: runs(day.unknown),
        },
      ]
    : [];
  if (!day.spread && unknown.length > 0) return { rows: unknown };
  if (!day.spread)
    return {
      rows: [],
      footer: <p className="text-muted-foreground">No finished run of this day</p>,
    };
  return {
    rows: [
      {
        key: "median",
        swatch: "bg-sage-ink",
        label: "Median",
        value: format.value(day.spread.median),
      },
      {
        key: "half",
        swatch: "bg-sage/40",
        label: "Half of the runs",
        value: `${format.value(day.spread.p25)} – ${format.value(day.spread.p75)}`,
      },
      ...(day.runs === undefined ? [] : [{ key: "runs", label: "Runs", value: day.runs }]),
      ...unknown,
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
  format = DURATION,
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
  /** What it measures: its y scale and how a value reads; durations by default. */
  format?: SpreadFormat;
}) {
  const scale = format.scale(Math.max(0, ...days.map((day) => day.spread?.p75 ?? 0)));
  const y = (value: number) => BASE - (value / scale.top) * PLOT;
  const empty = days.filter((day) => !day.spread).length;
  const unknown = days.some((day) => (day.unknown ?? 0) > 0);
  return (
    <TrendChart
      title={title}
      id={id}
      summary={`${title}: the median per day over ${String(days.length)} days, ${String(empty)} without a run`}
      days={days}
      figures={[]}
      legend={legend(unknown)}
      height={(unknown ? RINGS + 4 : LANE) + LABELS}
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
          <UnknownRings {...props} y={y} />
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
      tooltip={(day) => tip(day, format)}
      drill={drill}
    />
  );
}
