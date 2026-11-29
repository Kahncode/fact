import type { Schemas } from "@/api/client";
import { RelativeTime } from "@/components/relative-time";
import { formatDuration, formatUsd } from "@/lib/format";
import { cn } from "@/lib/utils";

type Run = Schemas["RunRow"];

// One row of the Runs page: status, task, where it is (or how it ended), who started it, when, how long,
// what it cost, and its PRs.

const OUTCOME_LABELS: Record<string, string> = {
  succeeded: "Succeeded",
  nothing_to_do: "Nothing to do",
  failed: "Failed",
  needs_human: "Needs a person",
  stopped: "Stopped",
};

function statusTone(run: Run): string {
  if (run.status === "queued") return "bg-status-queued";
  if (run.status === "running") return "bg-status-running";
  if (run.status === "waiting" || run.outcome === "needs_human") return "bg-status-waiting";
  if (run.outcome === "failed") return "bg-status-failed";
  if (run.outcome === "stopped") return "bg-status-queued";
  return "bg-status-passed";
}

function StatusBadge({ run }: { run: Run }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm">
      <span aria-hidden="true" className={cn("size-2.5 shrink-0 rounded-full", statusTone(run))} />
      {run.status}
    </span>
  );
}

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

const PR_TONES: Record<string, string> = {
  open: "border-status-running/50",
  merged: "border-status-passed/60",
  closed: "border-status-failed/50",
};

/** `fact:needs-review` reads "needs review". */
function labelText(label: string): string {
  return label.replace(/^fact:/, "").replace(/-/g, " ");
}

function PullRequestChips({ prs = [] }: { prs: Run["prs"] }) {
  if (prs.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <ul aria-label="Pull requests" className="flex flex-wrap gap-1">
      {prs.map((pr) => (
        <li key={pr.url}>
          <a
            href={pr.url}
            target="_blank"
            rel="noreferrer"
            className={cn(
              "inline-flex items-center gap-1 rounded-md border bg-card px-1.5 py-0.5 text-xs hover:bg-accent",
              pr.state && PR_TONES[pr.state],
            )}
          >
            <span className="font-mono">
              {pr.repo.split("/").pop()}#{pr.number}
            </span>
            {pr.state && <span>{pr.state}</span>}
            {pr.label && <span className="text-muted-foreground">· {labelText(pr.label)}</span>}
          </a>
        </li>
      ))}
    </ul>
  );
}

export function RunRow({
  run,
  project,
  now,
}: {
  run: Run;
  project?: string | undefined;
  now: Date;
}) {
  return (
    <tr data-run={run.id} className="border-t align-top">
      <td className="px-3 py-2 whitespace-nowrap">
        <StatusBadge run={run} />
      </td>
      <td className="max-w-80 px-3 py-2">
        <code className="text-sm">{run.task_key}</code>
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
