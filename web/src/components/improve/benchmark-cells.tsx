import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Change } from "@/components/improve/change";
import type { Measure } from "@/components/improve/measures";
import { Sparkline } from "@/components/improve/sparkline";
import { RunDot } from "@/components/runs/run-bits";
import { StatusChip } from "@/components/ui/chip";
import { change } from "@/lib/improve";
import { runState } from "@/lib/run-status";
import type { Status } from "@/lib/status";

// What the Benchmarks list and a benchmark task's page both show (docs/spec/benchmarks.md, The Benchmarks view): where
// a task stands, its latest runs as dots, and a measure's latest median with its change and its line.

type Point = Schemas["PointOut"];
type Progress = Schemas["TaskProgress"];

const STATES: Record<Progress["state"], { status: Status; label: string }> = {
  never_run: { status: "queued", label: "Never run" },
  waiting: { status: "queued", label: "Waiting" },
  running: { status: "running", label: "Running" },
  up_to_date: { status: "passed", label: "Up to date" },
  outdated: { status: "queued", label: "Out of date" },
};

/** Where a benchmark task stands: up to date, running with how many of its runs ended, waiting, never run. */
export function ProgressChip({
  progress,
  size = "default",
}: {
  progress: Progress | undefined;
  size?: "default" | "sm";
}) {
  const { status, label } = STATES[progress?.state ?? "never_run"];
  const repetitions = progress?.repetitions;
  return (
    <StatusChip status={status} size={size}>
      {label}
      {progress?.state === "running" &&
        repetitions &&
        `, ${String(progress.runs_ended)} of ${String(repetitions)}`}
    </StatusChip>
  );
}

/** A version's runs, a dot each, linking to its run. */
export function RunDots({
  project,
  runs,
}: {
  project: string;
  runs: readonly Pick<Schemas["PointRun"], "id" | "status" | "outcome">[];
}) {
  if (runs.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {runs.map((run, index) => {
        const at = { status: run.status, outcome: run.outcome ?? null };
        return (
          <Link
            key={run.id}
            to="/projects/$project/runs/$runId"
            params={{ project, runId: run.id }}
            aria-label={`Run ${String(index + 1)}: ${runState(at)}`}
            className="inline-flex rounded-xs p-0.5 hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            <RunDot run={at} />
          </Link>
        );
      })}
    </span>
  );
}

/** A measure's newest median and its change since the one before, over its line. */
export function LatestMeasure({
  points,
  measure,
  title,
  line = true,
}: {
  /** Oldest first. */
  points: readonly Point[];
  measure: Measure;
  /** The benchmark task's, which names the line. */
  title: string;
  line?: boolean;
}): ReactNode {
  const values = points.flatMap((point) => measure.spread(point)?.median ?? []);
  const last = values.at(-1);
  if (last === undefined) return line ? <span className="text-muted-foreground">—</span> : null;
  const { value } = measure.format;
  return (
    <span className="inline-flex flex-col items-end gap-1">
      <span className="inline-flex items-baseline gap-1.5 whitespace-nowrap">
        {value(last)}
        <Change fraction={change(values.at(-2), last)} better={measure.better} />
      </span>
      {line && values.length > 1 && (
        <Sparkline
          values={values}
          label={`${measure.label} of ${title}, oldest first: ${values.map(value).join(", ")}`}
        />
      )}
    </span>
  );
}
