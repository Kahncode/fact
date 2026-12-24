import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { benchmarkPointsQuery, benchmarkTaskQuery, useRunBenchmarks } from "@/api/improve-queries";
import { Icon } from "@/components/icons";
import { ActionError } from "@/components/improve/improve-actions";
import { ImproveNav } from "@/components/improve/improve-nav";
import { PointsChart } from "@/components/improve/points-chart";
import { PointsTable } from "@/components/improve/points-table";
import { DOLLARS, DURATION } from "@/components/insights/spread-format";
import { Markdown } from "@/components/markdown";
import { Page } from "@/components/page";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Section } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import { Surface } from "@/components/ui/surface";
import { comparisons, shortVersion, timelineMarks } from "@/lib/improve";
import { useNarrowFrame } from "@/lib/narrow";

// A benchmark task's page (docs/spec/benchmarks.md, Benchmarks), `improve/benchmarks/<key>`: what it
// was copied from and where it starts, its cost and machine time per run over its points, marked where what ran
// changed, then its points, switched to a comparison's (one point per variant of an experiment) when it has any.

type Task = Schemas["BenchmarkTaskOut"];
type Point = Schemas["PointOut"];

const DEFAULT = "default";

function Subtitle({ task }: { task: Task }) {
  const bases = Object.values(task.base_sha ?? {});
  return (
    <>
      {task.copied_from ? (
        <>
          Copied from <span className="font-mono">{task.copied_from}</span>
        </>
      ) : (
        "Written by hand"
      )}
      {bases.length > 0 && (
        <>
          {" · base "}
          <span className="font-mono">{bases.map(shortVersion).join(", ")}</span>
        </>
      )}
      {task.latest && ` · ${String(task.latest.repetitions)} runs per point`}
    </>
  );
}

function Timeline({ points }: { points: readonly Point[] }) {
  const marks = timelineMarks(points);
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Surface>
        <PointsChart
          id="bench-cost"
          title="Cost per run"
          points={points}
          measure="cost_usd"
          marks={marks}
          format={DOLLARS}
        />
      </Surface>
      <Surface>
        <PointsChart
          id="bench-time"
          title="Machine time per run"
          points={points}
          measure="machine_seconds"
          marks={marks}
          format={DURATION}
        />
      </Surface>
    </div>
  );
}

function Points({ project, points }: { project: string; points: readonly Point[] }) {
  const [shown, setShown] = useState(DEFAULT);
  const compared = comparisons(points);
  const rows = points.filter((point) => (point.experiment ?? DEFAULT) === shown);
  return (
    <Section
      id="bench-points"
      title="Points"
      count={rows.length}
      actions={
        compared.length > 0 && (
          <Segmented
            label="Points of"
            segments={[
              { id: DEFAULT, label: "Default" },
              ...compared.map((name) => ({ id: name, label: `${name}: variants` })),
            ]}
            value={shown}
            onChange={setShown}
          />
        )
      }
    >
      <PointsTable project={project} points={rows} compared={shown !== DEFAULT} />
    </Section>
  );
}

function Body({
  project,
  task,
  points,
}: {
  project: string;
  task: Task;
  points: readonly Point[];
}) {
  const timeline = points.filter((point) => !point.experiment);
  if (points.length === 0) {
    return (
      <Empty title="No points yet" sketch="clock" size="page">
        It takes a few laps.
      </Empty>
    );
  }
  return (
    <>
      {timeline.length > 0 && <Timeline points={timeline} />}
      <Points project={project} points={points} />
      <p className="text-xs text-muted-foreground">
        {task.title} keeps one timeline: a new point whenever the config, fact or what ran behind
        the harness changes.
      </p>
    </>
  );
}

export function BenchmarkTaskView({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useQuery(benchmarkTaskQuery(project, taskKey));
  const points = useQuery(benchmarkPointsQuery(project, taskKey));
  const run = useRunBenchmarks(project);
  const [text, setText] = useState(false);
  const title = task.data?.title ?? "Benchmark task";
  useNarrowFrame({
    back: { label: "Benchmarks", to: "/projects/$project/improve/benchmarks", params: { project } },
  });
  const sidebar = (
    <ImproveNav
      project={project}
      view="benchmarks"
      sub={{
        label: title,
        link: {
          to: "/projects/$project/improve/benchmarks/$key",
          params: { project, key: taskKey },
        },
      }}
    />
  );
  const actions = (
    <div className="flex flex-col items-end gap-1">
      <div className="flex gap-2">
        <Button
          variant="secondary"
          aria-expanded={text}
          onClick={() => {
            setText(!text);
          }}
        >
          Task text
        </Button>
        <Button
          writes
          variant="secondary"
          pending={run.isPending}
          onClick={() => {
            run.mutate(taskKey);
          }}
        >
          <Icon name="start" />
          Run
        </Button>
      </div>
      <ActionError error={run.error} what="run it" />
    </div>
  );
  return (
    <Page
      title={title}
      subtitle={task.data ? <Subtitle task={task.data} /> : undefined}
      sidebar={sidebar}
      actions={task.data ? actions : undefined}
    >
      {task.isError && (
        <ErrorState
          message="Could not load the benchmark task."
          onRetry={() => void task.refetch()}
        />
      )}
      {text && task.data && (
        <Surface>
          <Markdown text={task.data.body || "_No body._"} />
        </Surface>
      )}
      {points.isPending && <Loading label="Loading its points…" />}
      {points.isError && (
        <ErrorState message="Could not load its points." onRetry={() => void points.refetch()} />
      )}
      {task.data && points.data && <Body project={project} task={task.data} points={points.data} />}
    </Page>
  );
}
