import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { artifactTextQuery, taskRunsQuery } from "@/api/run-queries";
import { RelativeTime } from "@/components/relative-time";
import { StatusBadge } from "@/components/runs/run-bits";
import { ErrorState } from "@/components/states";
import { OUTCOME_LABELS } from "@/lib/run-status";

type Run = Schemas["RunDetail"];

// What came before and after: the handoff note a stopped run left for the next run of its task, and the task's
// other runs.

/** The note, as plain text: it is agent-written, so it is never rendered as markup. */
export function HandoffNote({ noteRef }: { noteRef: string }) {
  const note = useQuery(artifactTextQuery(noteRef));
  return (
    <section aria-label="Handoff note" className="flex flex-col gap-2">
      <h2 className="text-lg font-semibold">Handoff note</h2>
      {note.isError && (
        <ErrorState
          message="Could not load the handoff note."
          onRetry={() => void note.refetch()}
        />
      )}
      {note.data !== undefined && (
        <pre className="max-h-96 reading overflow-auto rounded-md border bg-card p-3 text-sm whitespace-pre-wrap">
          {note.data}
        </pre>
      )}
    </section>
  );
}

export function EarlierRuns({ run, project }: { run: Run; project: string | undefined }) {
  const runs = useQuery(taskRunsQuery(run.task_key, project));
  const others = (runs.data ?? []).filter((other) => other.id !== run.id);
  if (others.length === 0) return null;
  return (
    <section aria-label="Other runs of the task" className="flex flex-col gap-2">
      <h2 className="text-lg font-semibold">Other runs of the task</h2>
      <ul className="flex flex-col gap-1 text-sm">
        {others.map((other) => (
          <li key={other.id} className="flex flex-wrap items-center gap-3">
            <StatusBadge run={other} />
            <span>{other.outcome ? (OUTCOME_LABELS[other.outcome] ?? other.outcome) : ""}</span>
            {project ? (
              <Link
                to="/$project/runs/$runId"
                params={{ project, runId: other.id }}
                className="font-mono text-xs text-sage-ink hover:underline"
              >
                {other.workflow_id}
              </Link>
            ) : (
              <code className="text-xs">{other.workflow_id}</code>
            )}
            <RelativeTime value={other.started_at ?? other.created_at} />
          </li>
        ))}
      </ul>
    </section>
  );
}
