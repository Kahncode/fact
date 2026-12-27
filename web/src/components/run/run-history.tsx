import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { artifactTextQuery, taskRunsQuery } from "@/api/run-queries";
import { LinkifiedText } from "@/components/linkified-text";
import { ErrorState } from "@/components/states";
import { RunRows } from "@/components/tasks/run-rows";
import { TaskRuns } from "@/components/tasks/task-runs";
import { CopyBox } from "@/components/ui/copy-button";
import { FoldedCard } from "@/components/ui/folded-card";
import { Section } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { apiDate } from "@/lib/format";
import { useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];

// What came before and after: the handoff note the run left for the next run of its task, and the task's
// runs before this one.

/** The note's text with its copy button, full width, as plain text: it is never rendered as markup. */
export function HandoffNoteText({
  noteRef,
  framed = true,
}: {
  noteRef: string;
  /** In a card of its own; not inside one (a folded card). */
  framed?: boolean;
}) {
  const note = useQuery(artifactTextQuery(noteRef));
  if (note.isError) {
    return (
      <ErrorState
        message="Could not load the handoff note"
        error={note.error}
        onRetry={() => void note.refetch()}
      />
    );
  }
  if (note.data === undefined) return null;
  return (
    <CopyBox
      text={note.data}
      label="Copy the handoff note"
      scroll="max-h-96"
      className={framed ? CARD : "bg-card"}
    >
      <pre
        className={cn("w-full reading text-sm wrap-anywhere whitespace-pre-wrap", framed && "p-3")}
      >
        <LinkifiedText text={note.data} />
      </pre>
    </CopyBox>
  );
}

/** The handoff note's section; on a narrow window a card like those under it, unfolded. */
export function HandoffNote({ noteRef }: { noteRef: string }) {
  if (useNarrow())
    return (
      <FoldedCard title="Handoff note" open>
        <HandoffNoteText noteRef={noteRef} framed={false} />
      </FoldedCard>
    );
  return (
    <Section id="handoff-note" title="Handoff note">
      <HandoffNoteText noteRef={noteRef} />
    </Section>
  );
}

/**
 * The task's runs that began before this one, in the same table as the task's page (`TaskRuns`); on a narrow window a
 * folded card with how many, listing them.
 */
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
  const narrow = useNarrow();
  const began = apiDate(run.created_at).getTime();
  const previous = (runs.data ?? []).filter(
    (other) => other.id !== run.id && apiDate(other.created_at).getTime() < began,
  );
  if (!project || previous.length === 0) return null;
  if (narrow)
    return (
      <FoldedCard title="Previous runs" value={previous.length}>
        <RunRows project={project} runs={previous} />
      </FoldedCard>
    );
  return (
    <Section id="previous-runs" title="Previous runs">
      <TaskRuns project={project} runs={previous} now={now} />
    </Section>
  );
}
