import type { Schemas } from "@/api/client";
import { formatDuration } from "@/lib/format";
import { ATTEMPT_BUCKETS, attemptsPerRun, formatShare } from "@/lib/insights";
import { cn } from "@/lib/utils";
import { formatChange } from "@/lib/workflow-versions";

// The cells of a workflow's stage table (docs/spec/11-ui-and-notifications.md, Workflow dashboard, Stages): a count
// with its share, attempts per run over a small bar of how many runs needed the stage once, twice, three times, four or
// more, the average time per run over a bar, and the stage's time day by day as a sparkline with its change.

type StageInsight = Schemas["StageInsight"];

export function StageName({ stage, newIn }: { stage: StageInsight; newIn: number | null }) {
  return (
    <span className="inline-flex flex-wrap items-baseline gap-2">
      <span className="font-medium">{stage.label}</span>
      {newIn !== null && (
        <span className="rounded-full border px-1.5 text-xs whitespace-nowrap text-muted-foreground">
          new in v{newIn}
        </span>
      )}
    </span>
  );
}

export function CountShare({ count, of }: { count: number; of: number }) {
  return (
    <>
      {count} <span className="text-muted-foreground">({formatShare(of ? count / of : null)})</span>
    </>
  );
}

export function AttemptsCell({ stage }: { stage: StageInsight }) {
  const runs = ATTEMPT_BUCKETS.reduce((sum, bucket) => sum + stage.attempt_runs[bucket.key], 0);
  const said = ATTEMPT_BUCKETS.map(
    (bucket) => `${String(stage.attempt_runs[bucket.key])} ${bucket.label.toLowerCase()}`,
  ).join(", ");
  return (
    <span className="inline-flex items-center justify-end gap-2">
      <span
        role="img"
        aria-label={`Runs by attempts: ${said}`}
        title={said}
        className="flex h-2 w-16 gap-px overflow-hidden rounded-sm bg-paper-sunken"
      >
        {runs > 0 &&
          ATTEMPT_BUCKETS.map(
            (bucket) =>
              stage.attempt_runs[bucket.key] > 0 && (
                <span
                  key={bucket.key}
                  className={bucket.swatch}
                  style={{ width: `${String((stage.attempt_runs[bucket.key] / runs) * 100)}%` }}
                />
              ),
          )}
      </span>
      <span className="w-8 text-right">{attemptsPerRun(stage)}</span>
    </span>
  );
}

export function TimeCell({ seconds, largest }: { seconds: number; largest: number }) {
  return (
    <span className="inline-flex items-center justify-end gap-2">
      <span aria-hidden="true" className="flex h-2 w-16 justify-start rounded-sm bg-paper-sunken">
        <span
          className="rounded-sm bg-sage"
          style={{ width: `${String(largest > 0 ? (seconds / largest) * 100 : 0)}%` }}
        />
      </span>
      <span className="w-16 text-right">{formatDuration(seconds)}</span>
    </span>
  );
}

const SPARK = { width: 80, height: 20 };

/** The daily median as a line, broken on days without a run; a lone day is a dot. */
function Sparkline({ stage }: { stage: StageInsight }) {
  const values = stage.days.map((day) => day.seconds?.median ?? null);
  const top = Math.max(0, ...values.map((value) => value ?? 0)) || 1;
  const step = SPARK.width / Math.max(1, values.length - 1);
  const x = (index: number) => (values.length === 1 ? SPARK.width / 2 : index * step);
  const y = (value: number) => SPARK.height - 2 - (value / top) * (SPARK.height - 4);
  const runs: number[][] = [];
  values.forEach((value, index) => {
    if (value === null) return;
    const last = runs.at(-1);
    if (last?.at(-1) === index - 1) last.push(index);
    else runs.push([index]);
  });
  return (
    <svg
      aria-hidden="true"
      width={SPARK.width}
      height={SPARK.height}
      viewBox={`0 0 ${String(SPARK.width)} ${String(SPARK.height)}`}
      className="shrink-0 overflow-visible"
    >
      {runs.map((indexes) =>
        indexes.length === 1 ? (
          <circle
            key={indexes[0]}
            cx={x(indexes[0] ?? 0)}
            cy={y(values[indexes[0] ?? 0] ?? 0)}
            r={1.5}
            className="fill-sage-ink"
          />
        ) : (
          <polyline
            key={indexes[0]}
            points={indexes
              .map((index) => `${String(x(index))},${String(y(values[index] ?? 0))}`)
              .join(" ")}
            fill="none"
            strokeWidth={1.5}
            strokeLinejoin="round"
            className="stroke-sage-ink"
          />
        ),
      )}
    </svg>
  );
}

export function TrendCell({ stage }: { stage: StageInsight }) {
  const change = formatChange(
    stage.machine_seconds_per_run,
    stage.previous_machine_seconds_per_run,
    "relative",
  );
  return (
    <span className="inline-flex items-center justify-end gap-2">
      <Sparkline stage={stage} />
      <span className={cn("w-12 text-right", change === null && "text-muted-foreground")}>
        {change ?? "—"}
      </span>
    </span>
  );
}
