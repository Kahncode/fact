import { MarkLink } from "@/components/insights/chart-links";
import type { Highlight } from "@/components/insights/day-marks";
import { HEIGHT, WIDTH, dayLabel, topRounded } from "@/lib/day-chart";
import type { DrillFilter, DrillScope } from "@/lib/drill";
import { axisTop, type Bucket, type Day } from "@/lib/insights";

// The stacked bars of a per-day chart (`day-charts.tsx`): a 2px surface gap between segments, 4px rounded tops
// anchored to the baseline, a recessive grid, each day's whole column its hover target, and with a scope a link over
// each segment (`MarkLink`).

const GAP = 2;

/** Each shown segment's bucket, top and height, from the baseline up. */
function segments<K extends string>(day: Day<K>, buckets: readonly Bucket<K>[], top: number) {
  const shown = buckets.filter((bucket) => day[bucket.key] > 0);
  const heights = shown.map((bucket) => (day[bucket.key] / top) * HEIGHT);
  return shown.map((bucket, index) => {
    const below = heights.slice(0, index).reduce((sum, height) => sum + height, 0);
    const height = heights[index] ?? 0;
    return { bucket, y: HEIGHT - below - height, height, last: index === shown.length - 1 };
  });
}

export interface Chart<K extends string> {
  title: string;
  id: string;
  unit: string; // what a bar counts, plural: "runs", "PRs"
  one: string; // the same, singular: "run", "PR"
  buckets: readonly Bucket<K>[];
  /** The Runs filter of a bucket's runs, on one day or (without it) over the window. */
  filter: (bucket: K, day?: string) => DrillFilter;
}

/** Each day's bar: where it sits and its segments. */
function bars<K extends string>(chart: Chart<K>, days: readonly Day<K>[]) {
  const top = axisTop(days, chart.buckets);
  const slot = WIDTH / Math.max(1, days.length);
  const width = Math.max(2, Math.min(slot * 0.7, 32));
  return days.map((day, index) => ({
    day,
    index,
    slot,
    x: index * slot + (slot - width) / 2,
    width,
    segments: segments(day, chart.buckets, top),
  }));
}

function Bar<K extends string>({
  x,
  width,
  shown,
}: {
  x: number;
  width: number;
  shown: ReturnType<typeof segments<K>>;
}) {
  return (
    <>
      {shown.map(({ bucket, y, height, last }, index) => {
        const drawn = Math.max(1, height - (index > 0 ? GAP : 0)); // the gap sits under each segment above the first
        return last ? (
          <path key={bucket.key} d={topRounded(x, y, width, drawn)} className={bucket.fill} />
        ) : (
          <rect key={bucket.key} x={x} y={y} width={width} height={drawn} className={bucket.fill} />
        );
      })}
    </>
  );
}

export function YAxis({ top }: { top: number }) {
  return (
    <div
      aria-hidden="true"
      className="flex flex-col justify-between pb-5 text-right font-mono text-xs text-muted-foreground"
    >
      <span>{top}</span>
      <span>{top / 2}</span>
      <span>0</span>
    </div>
  );
}

export function Gridlines() {
  return (
    <>
      {[0, 0.5, 1].map((share) => (
        <line
          key={share}
          x1={0}
          x2={WIDTH}
          y1={HEIGHT * share}
          y2={HEIGHT * share}
          className="stroke-line"
          strokeWidth={1}
          vectorEffect="non-scaling-stroke"
        />
      ))}
    </>
  );
}

export function Bars<K extends string>({
  chart,
  days,
  highlight,
  onHover,
}: {
  chart: Chart<K>;
  days: readonly Day<K>[];
  highlight: Highlight;
  onHover: (index: number) => void;
}) {
  return (
    <>
      {bars(chart, days).map(({ day, index, slot, x, width, segments: shown }) => (
        <g key={day.day} opacity={highlight && !highlight(day.day) ? 0.3 : undefined}>
          <Bar x={x} width={width} shown={shown} />
          {/* The hit target is the day's whole column, wider and taller than its bar. */}
          <rect
            x={index * slot}
            y={0}
            width={slot}
            height={HEIGHT}
            fill="transparent"
            onMouseEnter={() => {
              onHover(index);
            }}
          />
        </g>
      ))}
    </>
  );
}

/** A link over each segment, as a share of the plot, which stretches its image to its box. */
export function SegmentLinks<K extends string>({
  chart,
  days,
  scope,
  onHover,
}: {
  chart: Chart<K>;
  days: readonly Day<K>[];
  scope: DrillScope;
  onHover: (index: number) => void;
}) {
  const share = (value: number, of: number) => `${String((value / of) * 100)}%`;
  return bars(chart, days).flatMap(({ day, index, x, width, segments: shown }) =>
    shown.map(({ bucket, y, height }) => (
      <MarkLink
        key={`${day.day}:${bucket.key}`}
        drill={{ ...scope, filter: chart.filter(bucket.key, day.day) }}
        label={`${dayLabel(day.day)}, ${bucket.label}: ${String(day[bucket.key])} ${chart.unit}`}
        style={{
          left: share(x, WIDTH),
          width: share(width, WIDTH),
          top: share(y, HEIGHT),
          height: share(height, HEIGHT),
        }}
        onPoint={() => {
          onHover(index);
        }}
      />
    )),
  );
}
