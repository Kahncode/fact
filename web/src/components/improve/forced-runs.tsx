import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { StatusBadge } from "@/components/runs/run-bits";
import { Section } from "@/components/ui/heading";
import { formatUsd } from "@/lib/format";
import type { Column } from "@/lib/table";

// An experiment's forced runs (docs/spec/experiments.md, Run on a task): the live runs Run on a task
// started, apart from the arms, which never count them. Each with its outcome (running ones too), task, variant,
// cost and scores; one that ended without reaching the experiment's code says so. Absent with none.

type ForcedRun = Schemas["ForcedRun"];

function columns(project: string): Column<ForcedRun>[] {
  return [
    {
      id: "outcome",
      header: "Status",
      cell: (run) => (
        <span className="flex flex-col items-start gap-0.5">
          <Link
            data-row-link
            to="/projects/$project/runs/$runId"
            params={{ project, runId: run.run_id }}
            className="inline-flex items-center gap-2 hover:underline"
          >
            <StatusBadge run={run} />
          </Link>
          {run.status === "finished" && !run.reached && (
            <span className="text-xs text-muted-foreground">
              Never reached the experiment&apos;s code
            </span>
          )}
        </span>
      ),
    },
    {
      id: "task",
      header: "Task",
      cell: (run) => (
        <span className="flex min-w-0 flex-col">
          <span className="font-mono text-xs">{run.task_key}</span>
          {run.task_title && <span className="truncate">{run.task_title}</span>}
        </span>
      ),
    },
    { id: "variant", header: "Variant", cell: (run) => run.variant, className: "font-mono" },
    {
      id: "cost",
      header: "Cost",
      cell: (run) => formatUsd(run.cost_usd),
      align: "right",
      className: "font-mono whitespace-nowrap",
    },
    {
      id: "scores",
      header: "Scores",
      cell: (run) => {
        const names = Object.keys(run.scores).sort();
        if (names.length === 0) return "—";
        return names.map((name) => `${name} ${(run.scores[name] ?? 0).toFixed(2)}`).join(", ");
      },
      className: "font-mono text-xs",
    },
  ];
}

export function ForcedRuns({ project, runs }: { project: string; runs: readonly ForcedRun[] }) {
  if (runs.length === 0) return null;
  return (
    <Section id="forced-runs" title="Forced runs">
      <DataTable
        label="Forced runs"
        columns={columns(project)}
        rows={runs}
        rowKey={(run) => run.run_id}
        minWidth="min-w-[36rem]"
      />
      <p className="mt-2 text-xs text-muted-foreground">
        Started with Run on a task, on a task a person picked: no arm or analysis counts them.
      </p>
    </Section>
  );
}
