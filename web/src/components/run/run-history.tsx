import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { artifactTextQuery, taskRunsQuery } from "@/api/run-queries";
import { LinkifiedText } from "@/components/linkified-text";
import { ErrorState } from "@/components/states";
import { TaskRuns } from "@/components/tasks/task-runs";
import { CopyBox } from "@/components/ui/copy-button";
import { Section } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { apiDate } from "@/lib/format";

type Run = Schemas["RunDetail"];

// What came before and after: the handoff note a stopped run left for the next run of its task, and the task's
// runs before this one.

/** The note's text with its copy button, full width, as plain text: it is never rendered as markup. */
export function HandoffNoteText({ noteRef }: { noteRef: string }) {
  const note = useQuery(artifactTextQuery(noteRef));
  if (note.isError) {
    return (
      <ErrorState message="Could not load the handoff note." onRetry={() => void note.refetch()} />
    );
  }
  if (note.data === undefined) return null;
  return (
    <CopyBox text={note.data} label="Copy the handoff note" scroll="max-h-96" className={CARD}>
      <pre className="w-full reading p-3 text-sm wrap-anywhere whitespace-pre-wrap">
        <LinkifiedText text={note.data} />
      </pre>
    </CopyBox>
  );
}

export function HandoffNote({ noteRef }: { noteRef: string }) {
  return (
    <Section id="handoff-note" title="Handoff note">
      <HandoffNoteText noteRef={noteRef} />
    </Section>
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
    <Section id="previous-runs" title="Previous runs">
      <TaskRuns project={project} runs={previous} now={now} />
    </Section>
  );
}
