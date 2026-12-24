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
import { Icon } from "@/components/icons";
import { AddBenchmarkForm } from "@/components/improve/add-benchmark";
import { CostLine, LatestCost, LatestTime, PointCount } from "@/components/improve/benchmark-cells";
import { ActionError, ChoiceButton } from "@/components/improve/improve-actions";
import { ImproveNav } from "@/components/improve/improve-nav";
import { Page } from "@/components/page";
import { Empty, LiveQuery } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Tag } from "@/components/ui/chip";
import type { Column } from "@/lib/table";

// Improve's Benchmarks view (docs/spec/benchmarks.md, Benchmarks), the tab's default: the project's
// benchmark tasks, each with what it was copied from, its points, its latest cost and machine time with the change
// since the point before, how its latest point went and a line of its cost; Add task, Compare (an experiment's
// variants, one point each) and Run (every task's current point). A row opens the task's timeline.

type Task = Schemas["BenchmarkTaskOut"];

function columns(project: string): Column<Task>[] {
  return [
    {
      id: "task",
      header: "Benchmark task",
      cell: (task) => (
        <div className="flex flex-col gap-0.5">
          <Link
            data-row-link
            to="/projects/$project/improve/benchmarks/$key"
            params={{ project, key: task.key }}
            className="font-medium hover:underline"
          >
            {task.title}
          </Link>
          <span className="flex flex-wrap gap-1">
            {task.work_type && <Tag muted>type:{task.work_type}</Tag>}
            {task.complexity && <Tag muted>complexity:{task.complexity}</Tag>}
            {!task.copied_from && <Tag muted>written by hand</Tag>}
          </span>
        </div>
      ),
      sort: (task) => task.title,
    },
    {
      id: "copied",
      header: "Copied from",
      cell: (task) =>
        task.copied_from ? (
          <span className="font-mono text-xs">{task.copied_from}</span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      id: "points",
      header: "Points",
      align: "right",
      className: "font-mono",
      cell: (task) => <PointCount project={project} taskKey={task.key} />,
    },
    {
      id: "cost",
      header: "Cost (latest)",
      hint: "The median cost of a run in the latest point, and its change since the point before.",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (task) => <LatestCost project={project} taskKey={task.key} />,
    },
    {
      id: "time",
      header: "Machine time (latest)",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (task) => <LatestTime project={project} taskKey={task.key} />,
    },
    {
      id: "succeeded",
      header: "Succeeded",
      hint: "How many runs of the latest point succeeded, of those that ended.",
      align: "right",
      className: "font-mono",
      cell: (task) =>
        task.latest ? `${String(task.latest.succeeded)}/${String(task.latest.runs)}` : "—",
    },
    {
      id: "line",
      header: "Cost over time",
      cell: (task) => <CostLine project={project} taskKey={task.key} title={task.title} />,
    },
  ];
}

function Actions({ project, onAdd }: { project: string; onAdd: () => void }) {
  const run = useRunBenchmarks(project);
  const compare = useCompareBenchmarks(project);
  const [asked, setAsked] = useState(false); // Compare's menu lists the experiments: read once it opens
  const experiments = useQuery({ ...experimentsQuery(project), enabled: asked });
  const declared = (experiments.data ?? []).filter((experiment) => experiment.declared);
  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex flex-wrap gap-2">
        <Button writes variant="secondary" onClick={onAdd}>
          <Icon name="add" />
          Add task
        </Button>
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
        <Button
          writes
          pending={run.isPending}
          onClick={() => {
            run.mutate(undefined);
          }}
        >
          <Icon name="start" />
          Run
        </Button>
      </div>
      <ActionError error={run.error} what="run the benchmarks" />
      <ActionError error={compare.error} what="compare" />
      {(run.data ?? compare.data) && (
        <Callout tone="neutral" role="status" icon="time">
          Filling {(run.data ?? compare.data)?.points.length ?? 0} points, behind the ready tasks.
        </Callout>
      )}
    </div>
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
        <Actions
          project={project}
          onAdd={() => {
            setAdding(true);
          }}
        />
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
              columns={columns(project)}
              rows={data}
              rowKey={(task) => task.key}
              linked
              rowKeys="Benchmarks"
              minWidth="min-w-[56rem]"
            />
          )
        }
      </LiveQuery>
    </Page>
  );
}
