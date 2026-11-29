import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { RelativeTime } from "@/components/relative-time";
import { PullRequestChips, StatusBadge } from "@/components/runs/run-bits";
import { formatDuration, formatUsd } from "@/lib/format";
import { OUTCOME_LABELS } from "@/lib/run-status";

type Run = Schemas["RunRow"];

// One row of the Runs page: status, task, where it is (or how it ended), who started it, when, how long,
// what it cost, and its PRs.

/** Where an active run is (its current stage), or how a finished one ended. */
function stageOrOutcome(run: Run): string {
  if (run.status === "finished") {
    return run.outcome ? (OUTCOME_LABELS[run.outcome] ?? run.outcome) : "Ended";
  }
  return run.current_stage?.label ?? "Not started";
}

function duration(run: Run, now: Date): string {
  if (!run.started_at) return "—";
  const end = run.ended_at ? new Date(run.ended_at) : now;
  return formatDuration((end.getTime() - new Date(run.started_at).getTime()) / 1000);
}

function Cost({ run }: { run: Run }) {
  const unknown = run.cost_unknown_steps;
  return (
    <span
      className="font-mono"
      title={unknown > 0 ? `${String(unknown)} agent step(s) reported no cost` : undefined}
    >
      {formatUsd(run.cost_usd)}
      {unknown > 0 && <span className="text-muted-foreground">+?</span>}
    </span>
  );
}

/** The task key, linking to the run's page once its project's name is known. */
function TaskKey({ run, projectName }: { run: Run; projectName: string | undefined }) {
  const key = <code className="text-sm">{run.task_key}</code>;
  if (!projectName) return key;
  return (
    <Link
      data-row-link
      to="/$project/runs/$runId"
      params={{ project: projectName, runId: run.id }}
      className="hover:underline"
    >
      {key}
    </Link>
  );
}

export function RunRow({
  run,
  project,
  projectName,
  now,
}: {
  run: Run;
  /** Shown under the task, for the runs across projects. */
  project?: string | undefined;
  /** The run's project, for the link to its page. */
  projectName: string | undefined;
  now: Date;
}) {
  return (
    <tr data-run={run.id} className="border-t align-top">
      <td className="px-3 py-2 whitespace-nowrap">
        <StatusBadge run={run} />
      </td>
      <td className="max-w-80 px-3 py-2">
        <TaskKey run={run} projectName={projectName} />
        {run.task_title && <p className="truncate text-sm">{run.task_title}</p>}
        {project && <p className="text-xs text-muted-foreground">{project}</p>}
      </td>
      <td className="px-3 py-2 text-sm">{stageOrOutcome(run)}</td>
      <td className="px-3 py-2 text-sm">{run.started_by}</td>
      <td className="px-3 py-2 text-sm whitespace-nowrap">
        <RelativeTime value={run.started_at ?? run.created_at} />
      </td>
      <td className="px-3 py-2 font-mono text-sm whitespace-nowrap">{duration(run, now)}</td>
      <td className="px-3 py-2 text-sm whitespace-nowrap">
        <Cost run={run} />
      </td>
      <td className="px-3 py-2">
        <PullRequestChips prs={run.prs} />
      </td>
    </tr>
  );
}
