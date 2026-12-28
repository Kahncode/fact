import { Fragment } from "react";

import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { RunDots } from "@/components/improve/benchmark-cells";
import { Figure } from "@/components/improve/comparison-figure";
import { TaskLink } from "@/components/links";
import { Empty } from "@/components/states";
import { Callout } from "@/components/ui/callout";
import { Section } from "@/components/ui/heading";
import { TOO_FEW } from "@/lib/arm-change";
import { counted, isGoing } from "@/lib/comparisons";
import { formatDuration, formatUsd } from "@/lib/format";
import { formatScore, scoreLabel } from "@/lib/improve";
import type { Column } from "@/lib/table";

// What a comparison measured (docs/spec/benchmarks.md, Results): a line per setup against the reference, how many of
// its runs succeeded first, then the same per task. Cost, machine time and scores are those of the runs that succeeded,
// so a setup with none shows none.

type Comparison = Schemas["ComparisonOut"];
type Result = Schemas["ArmResult"];
type Measured = Schemas["ComparedMeasure"];

/** The reference first, then the others. */
function referenceFirst(results: readonly Result[], reference: string): Result[] {
  const isReference = (result: Result) => result.setup === reference;
  return [...results.filter(isReference), ...results.filter((result) => !isReference(result))];
}

/** The setups whose runs, or the reference's, are too few to say anything of a change. */
function withTooFew({ results, reference }: Comparison): ReadonlySet<string> {
  const few = (result: Result | undefined) => (result?.ended ?? 0) < TOO_FEW;
  const base = few(results.find((result) => result.setup === reference));
  return new Set(results.filter((each) => base || few(each)).map((each) => each.setup));
}

function figures<T>(
  names: readonly string[],
  few: ReadonlySet<string>,
  whole: boolean,
  resultOf: (row: T) => Result,
): Column<T>[] {
  const column = (
    id: string,
    header: string,
    index: number,
    of: (result: Result) => Measured | null | undefined,
    format: (value: number) => string,
    score = false,
  ): Column<T> => {
    const cell = (row: T) => {
      const result = resultOf(row);
      const tooFew = few.has(result.setup);
      return (
        <Figure measured={of(result)} few={tooFew} whole={whole} score={score} format={format} />
      );
    };
    return {
      id,
      header,
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell,
      item: index + 1,
      itemCell: (row) =>
        of(resultOf(row)) && (
          <span className="inline-flex items-baseline gap-1">
            {score && <span>{header}</span>}
            {cell(row)}
          </span>
        ),
    };
  };
  return [
    column("cost", "Cost", 0, (result) => result.cost_usd, formatUsd),
    column("time", "Machine time", 1, (result) => result.machine_seconds, formatDuration),
    ...names.map((name, index) =>
      column(
        `score-${name}`,
        scoreLabel(name),
        index + 2,
        (result) => result.scores?.[name],
        formatScore,
        true,
      ),
    ),
  ];
}

function resultColumns(comparison: Comparison): Column<Result>[] {
  const names = comparison.score_names ?? [];
  return [
    {
      id: "setup",
      header: "Setup",
      cell: (result) => <span className="font-mono font-medium">{result.setup}</span>,
      item: "title",
    },
    {
      id: "succeeded",
      header: "Succeeded",
      align: "right",
      className: "font-mono font-bold whitespace-nowrap",
      cell: (result) => `${String(result.succeeded)} of ${String(result.ended)}`,
      item: 0,
      itemCell: (result) => (
        <span>
          <strong>
            {result.succeeded} of {result.ended}
          </strong>{" "}
          succeeded
        </span>
      ),
    },
    ...figures<Result>(names, withTooFew(comparison), true, (result) => result),
    {
      id: "none",
      header: "None",
      cell: (result) =>
        result.ended > 0 &&
        result.succeeded === 0 &&
        "No run succeeded, so no cost, time or score.",
      item: names.length + 3,
      itemOnly: true,
    },
  ];
}

/** Setups of one pool ran mostly on different machines, so their times may show the machines. */
function DifferentMachines({ machines }: { machines: readonly Schemas["SetupMachine"][] }) {
  if (machines.length === 0) return null;
  return (
    <Callout tone="attention" icon="info">
      <strong>Machine times may show the machines</strong>:{" "}
      {machines.map(({ setup, machine }, index) => (
        <Fragment key={setup}>
          {index === 0 ? "most runs of " : ", most of "}
          <span className="font-mono">{setup}</span>
          {index === 0 ? " were on " : " on "}
          <span className="font-mono">{machine}</span>
        </Fragment>
      ))}
      . Success, cost and scores do not depend on it.
    </Callout>
  );
}

export function ComparisonResult({ comparison }: { comparison: Comparison }) {
  const going = isGoing(comparison);
  if (comparison.runs_ended === 0)
    return (
      <Section id="result" title="Result">
        <Empty title="No runs yet" sketch="clock" size="section">
          {going ? "Good things take turns." : "It ended before its first lap."}
        </Empty>
      </Section>
    );
  const tasks = comparison.task_results.filter((task) => !task.left_out).length;
  return (
    <Section id="result" title="Result">
      {comparison.state === "finished" && comparison.too_few_runs && (
        <Callout tone="attention" icon="info">
          <strong>Too few runs to conclude</strong>: {counted(comparison.runs_each, "run")} each on{" "}
          {counted(tasks, "task")}. Run more to tell the setups apart.
        </Callout>
      )}
      <DifferentMachines machines={comparison.machines ?? []} />
      <DataTable
        label="Result"
        columns={resultColumns(comparison)}
        rows={referenceFirst(comparison.results, comparison.reference)}
        rowKey={(result) => result.setup}
        minWidth="min-w-[36rem]"
      />
      <p className="reading text-xs text-muted-foreground">
        {going && "So far. "}Each task is compared with itself, then the changes are combined. Cost,
        machine time and scores are those of the runs that succeeded.
      </p>
    </Section>
  );
}

interface TaskRow {
  task: Schemas["ComparedTask"];
  result: Result;
}

/** A task's heading: its title, the task it copies, and why it was left out. */
function TaskHeading({ project, task }: { project: string; task: Schemas["ComparedTask"] }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
      <span className="text-sm font-medium text-foreground">{task.title ?? task.key}</span>
      {task.copied_from && <TaskLink project={project} taskKey={task.copied_from} short />}
      {task.deleted && <span>Deleted from the benchmarks</span>}
      {task.left_out && <span className="font-normal">Left out: {task.left_out}</span>}
    </span>
  );
}

function taskColumns(project: string, comparison: Comparison): Column<TaskRow>[] {
  const names = comparison.score_names ?? [];
  return [
    {
      id: "setup",
      header: "Setup",
      cell: ({ result }) => <span className="font-mono">{result.setup}</span>,
      item: "title",
    },
    {
      id: "runs",
      header: "Runs",
      cell: ({ task, result }) => (
        <RunDots
          project={project}
          runs={(task.runs ?? []).filter((run) => run.setup === result.setup)}
        />
      ),
      item: 0,
    },
    ...figures<TaskRow>(names, withTooFew(comparison), false, (row) => row.result),
  ];
}

export function ComparisonByTask({
  project,
  comparison,
}: {
  project: string;
  comparison: Comparison;
}) {
  const tasks = comparison.task_results;
  if (comparison.runs_ended === 0 && !tasks.some((task) => task.left_out)) return null;
  const rows = tasks.flatMap((task) =>
    referenceFirst(task.results ?? [], comparison.reference).map((result): TaskRow => ({
      task,
      result,
    })),
  );
  const headings = new Map(
    tasks.map((task) => [task.key, <TaskHeading key={task.key} project={project} task={task} />]),
  );
  return (
    <Section id="by-task" title="By task">
      <DataTable
        label="By task"
        columns={taskColumns(project, comparison)}
        rows={rows}
        rowKey={({ task, result }) => `${task.key}:${result.setup}`}
        group={({ task }) => task.key}
        groups={[...headings.keys()]}
        groupHeading={(key) => headings.get(key)}
        minWidth="min-w-[36rem]"
      />
    </Section>
  );
}
