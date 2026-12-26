import { useState } from "react";

import type { Schemas } from "@/api/client";
import { BenchmarkRuns } from "@/components/improve/benchmark-runs";
import { HistoryTable } from "@/components/improve/history-table";
import { MeasureChart } from "@/components/improve/measure-chart";
import { COST, scoreMeasures, SUCCEEDED, TIME, type Measure } from "@/components/improve/measures";
import { Empty } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Section } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import {
  comparisonOf,
  comparisons,
  runRows,
  timelineOf,
  type HistoryEntry,
} from "@/lib/benchmark-history";

// A benchmark task's Results (docs/spec/benchmarks.md, The Benchmarks view): a chart per measure, all alike (the runs
// that succeeded, cost, machine time and the first score, the other scores a click away), then the History they number,
// switched to a comparison's variants when the task has one. Before its first runs ended there is nothing to chart: it
// shows those runs.

type Point = Schemas["PointOut"];
type Progress = Schemas["TaskProgress"];

const TIMELINE = "timeline";

function Charts({ entries, scores }: { entries: readonly HistoryEntry[]; scores: Measure[] }) {
  const [all, setAll] = useState(false);
  const [first, ...others] = scores;
  const shown = [SUCCEEDED, COST, TIME, ...(first ? [first] : []), ...(all ? others : [])];
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-2 gap-2 lg:gap-4">
        {shown.map((measure) => (
          <MeasureChart key={measure.id} entries={entries} measure={measure} />
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {others.length > 0 && (
          <Button
            variant="secondary"
            size="sm"
            aria-expanded={all}
            onClick={() => {
              setAll(!all);
            }}
          >
            {all
              ? "Show fewer scores"
              : `Show ${String(others.length)} more ${others.length === 1 ? "score" : "scores"}`}
          </Button>
        )}
        <p className="text-xs text-muted-foreground">
          Line: the median of each version&apos;s runs. Band: lowest to highest run.
          <span className="max-lg:hidden"> Numbers mark the changes below.</span>
        </p>
      </div>
    </div>
  );
}

function History({
  project,
  points,
  timeline,
  score,
}: {
  project: string;
  points: readonly Point[];
  timeline: readonly HistoryEntry[];
  score: Measure | undefined;
}) {
  const compared = comparisons(points);
  const [picked, setPicked] = useState(TIMELINE);
  const shown = picked === TIMELINE && timeline.length === 0 ? (compared[0] ?? picked) : picked;
  const experiment = shown === TIMELINE ? undefined : shown;
  return (
    <Section
      id="bench-history"
      title="History"
      actions={
        compared.length > 0 && (
          <Segmented
            label="History of"
            segments={[
              { id: TIMELINE, label: "Timeline" },
              ...compared.map((name) => ({ id: name, label: name })),
            ]}
            value={shown}
            onChange={setPicked}
            className="overflow-x-auto"
          />
        )
      }
    >
      <HistoryTable
        project={project}
        entries={experiment === undefined ? timeline : comparisonOf(points, experiment)}
        score={score}
        compared={experiment !== undefined}
      />
    </Section>
  );
}

/** The task's first runs, while they have not all ended. */
function FirstRuns({
  project,
  points,
  repetitions,
}: {
  project: string;
  points: readonly Point[];
  repetitions: number | undefined;
}) {
  const rows = runRows(points);
  return (
    <Section id="bench-first" title="First runs">
      <p className="reading text-sm text-muted-foreground">
        {repetitions && repetitions > 1
          ? `Each version is run ${String(repetitions)} times, so one lucky run decides nothing. `
          : ""}
        They start behind the ready tasks.
      </p>
      {rows.length > 0 && <BenchmarkRuns project={project} rows={rows} />}
    </Section>
  );
}

export function BenchmarkResults({
  project,
  progress,
  points,
  truncated,
}: {
  project: string;
  progress: Progress | undefined;
  /** Oldest first. */
  points: readonly Point[];
  /** Older ones were not read. */
  truncated: boolean;
}) {
  const going = progress?.state === "running" || progress?.state === "waiting";
  const [only] = points;
  if (going && points.length <= 1 && (only?.runs ?? 0) < (only?.repetitions ?? 1))
    return (
      <FirstRuns
        project={project}
        points={points}
        repetitions={only?.repetitions ?? progress.repetitions ?? undefined}
      />
    );
  if (points.length === 0)
    return (
      <Empty title="No runs yet" sketch="clock" size="page">
        It takes a few laps.
      </Empty>
    );
  const timeline = timelineOf(points, truncated);
  const scores = scoreMeasures(points);
  return (
    <>
      {timeline.length > 0 && <Charts entries={timeline} scores={scores} />}
      <History project={project} points={points} timeline={timeline} score={scores[0]} />
    </>
  );
}
