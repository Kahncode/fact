import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import {
  benchmarksQuery,
  experimentsQuery,
  useCompareBenchmarks,
  useRunBenchmarks,
} from "@/api/improve-queries";
import { DataTable } from "@/components/data-table";
import { OutsideSheet } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { AddBenchmarkForm } from "@/components/improve/add-benchmark";
import { LatestMeasure, ProgressChip, RunDots } from "@/components/improve/benchmark-cells";
import { BenchmarkFill } from "@/components/improve/benchmark-fill";
import { ActionError, ChoiceButton } from "@/components/improve/improve-actions";
import { ImproveNav } from "@/components/improve/improve-nav";
import { COST, scoreMeasures, TIME, type Measure } from "@/components/improve/measures";
import { TaskLink } from "@/components/links";
import { Page } from "@/components/page";
import { WhyOff } from "@/components/plan/session-actions";
import { Empty, LiveQuery } from "@/components/states";
import { Button } from "@/components/ui/button";
import { whyNoRun } from "@/lib/benchmark-history";
import type { Column } from "@/lib/table";

// Improve's Benchmarks view (docs/spec/benchmarks.md, The Benchmarks view), the tab's default: the project's benchmark
// tasks, each with where it stands, its latest runs, and its cost, machine time and first score with their change and
// their line; what still runs over them; Run all, Compare (an experiment's variants) and Add task. A row opens the
// task's page. It reads the list alone, never a task's whole history.

type Task = Schemas["BenchmarkTaskRow"];

function measureColumn(measure: Measure, item?: number): Column<Task> {
  const cell = (line: boolean) => (task: Task) => (
    <LatestMeasure points={task.recent ?? []} measure={measure} title={task.title} line={line} />
  );
  return {
    id: measure.id,
    header: measure.label,
    align: "right",
    className: "font-mono whitespace-nowrap",
    cell: cell(true),
    ...(item !== undefined && { item, itemCell: cell(false) }),
  };
}

function columns(project: string, score: Measure | undefined): Column<Task>[] {
  return [
    {
      id: "task",
      header: "Benchmark task",
      cell: (task) => (
        <div className="flex flex-col items-start gap-0.5">
          <TitleLink project={project} task={task} />
          <Origin project={project} task={task} />
        </div>
      ),
      sort: (task) => task.title,
      item: "title",
      itemCell: (task) => <TitleLink project={project} task={task} />,
    },
    {
      id: "state",
      header: "State",
      hint: "Up to date: every run it needs on today's workflow, fact version and harness has ended.",
      cell: (task) => <ProgressChip progress={task.progress} size="sm" />,
      item: 0,
    },
    {
      id: "runs",
      header: "Latest runs",
      cell: (task) => <RunDots project={project} runs={task.recent?.at(-1)?.run_list ?? []} />,
      item: 1,
      itemCell: (task) => {
        const runs = task.recent?.at(-1)?.run_list ?? [];
        return runs.length > 0 ? <RunDots project={project} runs={runs} /> : null;
      },
    },
    measureColumn(COST, 2),
    measureColumn(TIME, 3),
    ...(score ? [measureColumn(score)] : []),
    {
      id: "origin",
      header: "Copied from",
      cell: (task) => <Origin project={project} task={task} />,
      item: 4,
      itemOnly: true,
    },
  ];
}

function TitleLink({ project, task }: { project: string; task: Task }) {
  return (
    <Link
      data-row-link
      to="/projects/$project/improve/benchmarks/$key"
      params={{ project, key: task.key }}
      className="font-medium hover:underline focus-visible:outline-none"
    >
      {task.title}
    </Link>
  );
}

function Origin({ project, task }: { project: string; task: Task }) {
  if (!task.copied_from)
    return <span className="text-xs text-muted-foreground">Written by hand</span>;
  return <TaskLink project={project} taskKey={task.copied_from} short />;
}

/** The score the list shows: the first one of the tasks' newest runs. */
function firstScore(tasks: readonly Task[]): Measure | undefined {
  return scoreMeasures(tasks.flatMap((task) => task.recent?.at(-1) ?? [])).at(0);
}

/** Compare, whose menu reads the experiments once it opens. */
function Compare({ project }: { project: string }) {
  const compare = useCompareBenchmarks(project);
  const [asked, setAsked] = useState(false);
  const experiments = useQuery({ ...experimentsQuery(project), enabled: asked });
  const declared = (experiments.data ?? []).filter((experiment) => experiment.declared);
  return (
    <>
      <ChoiceButton
        label="Compare"
        icon="compare"
        menu="Compare the variants of"
        empty={
          experiments.data
            ? "No experiment declared."
            : experiments.isError
              ? "Could not load the experiments."
              : "Loading the experiments…"
        }
        onOpen={() => {
          setAsked(true);
        }}
        choices={declared.map((experiment) => ({ id: experiment.name, label: experiment.name }))}
        pending={compare.isPending}
        onPick={(name) => {
          compare.mutate(name);
        }}
      />
      <OutsideSheet>
        <ActionError error={compare.error} what="compare" />
      </OutsideSheet>
    </>
  );
}

function RunAll({ project, tasks }: { project: string; tasks: readonly Task[] }) {
  const run = useRunBenchmarks(project);
  const reasons = tasks.map((task) => whyNoRun(task.progress));
  const idle = reasons.every(Boolean);
  const why = !idle
    ? undefined
    : tasks.length === 0
      ? "Add a task first."
      : new Set(reasons).size === 1
        ? reasons[0]
        : "Every benchmark is up to date or going already.";
  return (
    <>
      <WhyOff why={why}>
        <Button
          writes
          variant="secondary"
          disabled={idle}
          pending={run.isPending}
          onClick={() => {
            run.mutate(undefined);
          }}
        >
          <Icon name="start" />
          Run all
        </Button>
      </WhyOff>
      <OutsideSheet>
        <ActionError error={run.error} what="run the benchmarks" />
      </OutsideSheet>
    </>
  );
}

export function BenchmarksView({ project }: { project: string }) {
  const tasks = useQuery(benchmarksQuery(project));
  const navigate = useNavigate();
  const [adding, setAdding] = useState(false);
  return (
    <Page
      title="Benchmarks"
      subtitle="Copies of past tasks, run dry again whenever the workflow, fact or the harness changes."
      sidebar={<ImproveNav project={project} view="benchmarks" />}
      actions={
        <Button
          writes
          onClick={() => {
            setAdding(true);
          }}
        >
          <Icon name="add" />
          Add task
        </Button>
      }
      more={
        <>
          <RunAll project={project} tasks={tasks.data ?? []} />
          <Compare project={project} />
        </>
      }
    >
      {adding && (
        <AddBenchmarkForm
          project={project}
          onCancel={() => {
            setAdding(false);
          }}
          onAdded={(key) =>
            void navigate({
              to: "/projects/$project/improve/benchmarks/$key",
              params: { project, key },
            })
          }
        />
      )}
      <BenchmarkFill project={project} />
      <LiveQuery
        query={tasks}
        source="the benchmarks"
        loading="Loading the benchmarks…"
        failed="Could not load the benchmarks."
        quiet
      >
        {(data) =>
          data.length === 0 ? (
            <Empty title="No benchmark tasks yet" sketch="boat" size="page">
              Same task, again and again.
            </Empty>
          ) : (
            <DataTable
              label="Benchmark tasks"
              columns={columns(project, firstScore(data))}
              rows={data}
              rowKey={(task) => task.key}
              linked
              rowKeys="Benchmarks"
              minWidth="min-w-[48rem]"
            />
          )
        }
      </LiveQuery>
    </Page>
  );
}
