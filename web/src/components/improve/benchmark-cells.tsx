import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { benchmarkPointsQuery } from "@/api/improve-queries";
import { Sparkline } from "@/components/improve/sparkline";
import { change, formatChange } from "@/lib/improve";
import { formatDuration, formatUsd } from "@/lib/format";
import { cn } from "@/lib/utils";

// The Benchmarks list's cells that read a task's whole timeline (`GET .../benchmarks/tasks/{key}/points`): its latest
// cost and machine time with the change since the point before, and its cost over time. Only points with no variant
// forced count: a comparison's points are beside the timeline, not on it.

type Point = Schemas["PointOut"];

/** The task's points with no variant forced, oldest first, once read. */
function useTimeline(project: string, key: string): Point[] | undefined {
  const points = useQuery(benchmarkPointsQuery(project, key)).data;
  return points?.filter((point) => point.experiment === null || point.experiment === undefined);
}

/**
 * A change for the worse in `status-failed`, for the better in `status-passed`: a rise in cost or time is worse, a rise
 * in a score (`higherIsBetter`) better.
 */
export function Change({
  fraction,
  higherIsBetter = false,
}: {
  fraction: number | undefined;
  higherIsBetter?: boolean;
}) {
  if (fraction === undefined) return null;
  const better = higherIsBetter ? fraction > 0.005 : fraction < -0.005;
  const worse = higherIsBetter ? fraction < -0.005 : fraction > 0.005;
  return (
    <span className={cn("text-xs", worse && "text-status-failed", better && "text-status-passed")}>
      {formatChange(fraction)}
    </span>
  );
}

function Latest({
  project,
  taskKey,
  measure,
  format,
}: {
  project: string;
  taskKey: string;
  measure: "cost_usd" | "machine_seconds";
  format: (value: number) => string;
}) {
  const timeline = useTimeline(project, taskKey) ?? [];
  const withValue = timeline.filter((point) => point[measure]);
  const last = withValue.at(-1)?.[measure]?.median;
  const before = withValue.at(-2)?.[measure]?.median;
  if (last === undefined) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="inline-flex items-baseline gap-1.5">
      {format(last)} <Change fraction={change(before, last)} />
    </span>
  );
}

export function LatestCost({ project, taskKey }: { project: string; taskKey: string }) {
  return <Latest project={project} taskKey={taskKey} measure="cost_usd" format={formatUsd} />;
}

export function LatestTime({ project, taskKey }: { project: string; taskKey: string }) {
  return (
    <Latest project={project} taskKey={taskKey} measure="machine_seconds" format={formatDuration} />
  );
}

export function CostLine({
  project,
  taskKey,
  title,
}: {
  project: string;
  taskKey: string;
  title: string;
}) {
  const timeline = useTimeline(project, taskKey) ?? [];
  const values = timeline.flatMap((point) => (point.cost_usd ? [point.cost_usd.median] : []));
  return (
    <Sparkline
      values={values}
      label={`Cost of ${title} over its points: ${values.map(formatUsd).join(", ")}`}
    />
  );
}

/** How many points the timeline holds. */
export function PointCount({ project, taskKey }: { project: string; taskKey: string }) {
  const timeline = useTimeline(project, taskKey);
  return <>{timeline?.length ?? "–"}</>;
}
