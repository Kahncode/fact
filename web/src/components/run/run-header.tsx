import type { Schemas } from "@/api/client";
import { PullRequestChips, StatusBadge } from "@/components/runs/run-bits";
import { OUTCOME_LABELS } from "@/lib/run-status";
import { waitReason } from "@/lib/run-wait";

type Run = Schemas["RunDetail"];
type Live = Schemas["WorkflowStatus"];

// The top of the run page: the task (its key linked to the tracker), the status and why it waits, and what the run
// produced (a change set's PRs, a deployment's URL).

function Deployments({ outputs }: { outputs: Run["outputs"] }) {
  const deployed = (outputs ?? []).filter((output) => output.kind === "deployment" && output.url);
  if (deployed.length === 0) return null;
  return (
    <ul aria-label="Deployments" className="flex flex-wrap gap-2 text-sm">
      {deployed.map((output) => (
        <li key={output.key}>
          <a
            href={output.url ?? undefined}
            target="_blank"
            rel="noreferrer"
            className="text-sage-ink hover:underline"
          >
            {output.key}
          </a>
        </li>
      ))}
    </ul>
  );
}

/** The task's key, linked to the tracker; the page's heading while the task has no title. */
function TaskKey({ run }: { run: Run }) {
  const key = run.task_title ? (
    <code className="text-sm">{run.task_key}</code>
  ) : (
    <h1 className="font-mono text-2xl font-semibold">{run.task_key}</h1>
  );
  if (!run.task_url) return key;
  return (
    <a href={run.task_url} target="_blank" rel="noreferrer" className="hover:underline">
      {key}
    </a>
  );
}

export function RunHeader({ run, live }: { run: Run; live: Live | undefined }) {
  const reason = waitReason(run, live);
  const outcome = run.outcome ? (OUTCOME_LABELS[run.outcome] ?? run.outcome) : null;
  return (
    <div className="flex flex-col gap-2">
      <TaskKey run={run} />
      {run.task_title && <h1 className="text-3xl font-semibold">{run.task_title}</h1>}
      <div className="flex flex-wrap items-center gap-3">
        <StatusBadge run={run} />
        {outcome && <span className="text-sm font-medium">{outcome}</span>}
        {reason && (
          <span role="status" className="rounded-md bg-status-waiting/20 px-2 py-0.5 text-sm">
            {reason}
          </span>
        )}
        {(run.prs ?? []).length > 0 && <PullRequestChips prs={run.prs} />}
        <Deployments outputs={run.outputs} />
      </div>
    </div>
  );
}
