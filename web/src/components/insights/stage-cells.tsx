import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Sparkline, type SparkDay } from "@/components/insights/stage-sparkline";
import { Tag } from "@/components/ui/chip";
import { Tooltip } from "@/components/ui/tooltip";
import { ATTEMPT_BUCKETS, attemptsPerRun, formatShare } from "@/lib/insights";
import { cn } from "@/lib/utils";

// The cells of a workflow's stage table (docs/spec/11-ui-and-notifications.md, Workflow dashboard, Stages): a count
// with its share; attempts per run beside a small bar of how many runs needed the stage once, twice, three times, four
// or more (each segment's tooltip names its bucket, runs and share); and a value per run (time, cost): its average, a
// sparkline of its daily median (`stage-sparkline.tsx`) and the change of its average, or `—` with a tooltip saying why there is none (nothing to compare
// against, or a previous value of 0).

type StageInsight = Schemas["StageInsight"];

const FOCUS_RING =
  "rounded-xs focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";

function runs(count: number): string {
  return `${String(count)} ${count === 1 ? "run" : "runs"}`;
}

export function StageName({ stage, newIn }: { stage: StageInsight; newIn: number | null }) {
  return (
    <span className="inline-flex flex-wrap items-baseline gap-2">
      <span className="font-medium">{stage.label}</span>
      {newIn !== null && <Tag muted>new in v{newIn}</Tag>}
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

/** "Twice: 4 runs (12%)": an attempts bucket, its runs and their share of the runs in the bar. */
function attemptsSegment(label: string, count: number, of: number): string {
  return `${label}: ${runs(count)} (${formatShare(of ? count / of : null)})`;
}

export function AttemptsCell({ stage }: { stage: StageInsight }) {
  const total = ATTEMPT_BUCKETS.reduce((sum, bucket) => sum + stage.attempt_runs[bucket.key], 0);
  return (
    <span className="inline-flex items-center justify-end gap-2">
      <span
        role="group"
        aria-label="Runs by attempts"
        className="flex h-2.5 w-20 gap-px rounded-sm bg-paper-sunken"
      >
        {total > 0 &&
          ATTEMPT_BUCKETS.map((bucket) => {
            const count = stage.attempt_runs[bucket.key];
            if (count === 0) return null;
            const said = attemptsSegment(bucket.label, count, total);
            return (
              <Tooltip key={bucket.key} content={said}>
                <span
                  role="img"
                  aria-label={said}
                  tabIndex={0}
                  className={cn(
                    "h-full first:rounded-l-sm last:rounded-r-sm hover:opacity-80",
                    bucket.swatch,
                    FOCUS_RING,
                  )}
                  style={{ width: `${String((count / total) * 100)}%` }}
                />
              </Tooltip>
            );
          })}
      </span>
      <span className="w-8 text-right">{attemptsPerRun(stage)}</span>
    </span>
  );
}

/**
 * A value per run: its average, the sparkline of its daily median, and the change of its average against the previous
 * window or version, or `—` with a tooltip saying why there is none: `missing` when there is no previous value (no run
 * reached the stage), or that it was 0, from which no percentage can be taken (its steps all failed, or none reported a
 * cost).
 */
export function PerRunCell({
  label,
  average,
  days,
  format,
  change,
  previous,
  missing,
}: {
  label: string;
  average: ReactNode;
  days: readonly SparkDay[];
  format: (value: number) => string;
  change: string | null;
  previous: number | null | undefined;
  missing: string;
}) {
  const why =
    previous === null || previous === undefined
      ? missing
      : `${format(previous)} per run before: no change to take from 0`;
  return (
    <span className="inline-flex items-center justify-end gap-3">
      <span className="text-right">{average}</span>
      <Sparkline label={label} days={days} format={format} />
      <span className="w-12 text-right">
        {change ?? (
          <Tooltip content={why}>
            <span
              tabIndex={0}
              aria-label={`No change: ${why}`}
              className={cn("text-muted-foreground", FOCUS_RING)}
            >
              —
            </span>
          </Tooltip>
        )}
      </span>
    </span>
  );
}
