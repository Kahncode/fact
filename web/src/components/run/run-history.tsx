import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { artifactTextQuery, taskRunsQuery } from "@/api/run-queries";
import { LinkifiedText } from "@/components/linkified-text";
import { ErrorState } from "@/components/states";
import { TaskRuns } from "@/components/tasks/task-runs";
import { apiDate } from "@/lib/format";

type Run = Schemas["RunDetail"];

// What came before and after: the handoff note a stopped run left for the next run of its task, and the task's
// runs before this one.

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
          <LinkifiedText text={note.data} />
        </pre>
      )}
    </section>
  );
}

/** The task's runs that began before this one, in the same table as the task's page (`TaskRuns`). */
export function PreviousRuns({
  run,
  project,
  now,
}: {
  run: Run;
  project: string | undefined;
  now: Date;
}) {
  const runs = useQuery(taskRunsQuery(run.task_key, project));
  const began = apiDate(run.created_at).getTime();
  const previous = (runs.data ?? []).filter(
    (other) => other.id !== run.id && apiDate(other.created_at).getTime() < began,
  );
  if (!project || previous.length === 0) return null;
  return (
    <section aria-labelledby="previous-runs" className="flex flex-col gap-2">
      <h2 id="previous-runs" className="text-lg font-semibold">
        Previous runs
      </h2>
      <TaskRuns project={project} runs={previous} now={now} />
    </section>
  );
}
