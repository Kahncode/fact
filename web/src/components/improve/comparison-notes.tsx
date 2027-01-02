import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useProjectPools } from "@/api/pool-queries";
import { Callout } from "@/components/ui/callout";
import { useReadOnly } from "@/lib/access";
import { counted, UNDECLARED } from "@/lib/comparisons";
import { poolName } from "@/lib/runners";

// The note under a comparison's header (docs/spec/benchmarks.md, The Comparisons view): what it waits for, why it ended
// early, or what the project no longer declares of it.

type Comparison = Schemas["ComparisonOut"];

/** How many ready tasks wait too; the API's count stops at the first few (`more_ready`). */
function readyText({ ready_tasks: ready, more_ready: more }: Comparison): string {
  if (more) return `${String(ready)} or more ready tasks wait`;
  return `${counted(ready, "ready task")} ${ready === 1 ? "waits" : "wait"}`;
}

/** What a waiting comparison waits for. */
function waitText(comparison: Comparison): ReactNode {
  const pool = <span className="font-mono">{poolName(comparison.waits_for_pool ?? "")}</span>;
  switch (comparison.waits_for) {
    case "paused":
      return "The project is paused: the comparison's runs start once it is resumed.";
    case "ready_tasks":
      return `${readyText(comparison)} too, and every 4th start goes to a background run.`;
    case "pool_paused":
      return (
        <>
          Runner pool {pool} is paused: the comparison's next runs start once the pool is resumed.
        </>
      );
    case "no_runner":
      return (
        <>No runner of pool {pool} is connected: the comparison's next runs start once one is.</>
      );
    case "background_runs":
      return "Another background run goes, and this comparison's come after it.";
    default:
      return "The next run starts as soon as a slot is free.";
  }
}

/**
 * What the project no longer declares of it: one of its pools, else its experiment. A reader is not given the pools, so
 * their note names no single cause.
 */
function Undeclared({ project, comparison }: { project: string; comparison: Comparison }) {
  const pools = useProjectPools(project);
  const readOnly = useReadOnly();
  const gone = pools.length > 0 && comparison.setups.find(({ pool }) => !pools.includes(pool));
  const what = readOnly ? (
    UNDECLARED
  ) : gone ? (
    <>
      The project no longer declares the runner pool{" "}
      <span className="font-mono">{poolName(gone.pool)}</span>.
    </>
  ) : comparison.experiment === null ? (
    "The project no longer declares one of these runner pools."
  ) : (
    <>
      The experiment has ended: the project no longer declares{" "}
      <span className="font-mono">{comparison.experiment}</span> with these variants.
    </>
  );
  return <Callout>{what} This comparison is kept with the runs.</Callout>;
}

/** Why it waits, why it ended early, or that it can no longer be compared again. */
export function ComparisonNotes({
  project,
  comparison,
}: {
  project: string;
  comparison: Comparison;
}) {
  const { state, ahead } = comparison;
  if (state === "waiting")
    return (
      <Callout icon="time" role="status">
        <strong>Waiting for a turn.</strong> {waitText(comparison)}
        {ahead > 0 &&
          ` ${counted(ahead, "comparison")} ${ahead === 1 ? "is" : "are"} ahead of this one.`}
      </Callout>
    );
  if (state === "ended_early")
    return (
      <Callout tone="attention" icon="info">
        <strong>Ended early</strong>: {comparison.end_reason ?? "The setups can no longer run."}{" "}
        What ran is kept.
      </Callout>
    );
  if (state !== "running" && !comparison.declared)
    return <Undeclared project={project} comparison={comparison} />;
  return null;
}
