import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { StatusChip } from "@/components/ui/chip";
import { Dialog } from "@/components/ui/dialog";
import { diffStat, statLabel, type FileChange } from "@/lib/plan-changes";
import { commitCounts, type Proposal } from "@/lib/proposal";
import { isSessionTaskKey } from "@/lib/task-key";

// The commit dialog (docs/spec/planning-sessions.md, Proposal and commit; docs/spec/ui-chats.md, Planning view): what
// Commit plan writes, in order (the spec files, the tasks to create or edit with their planned or ready state, how the
// session's own task ends), that nothing has reached the repository or the tracker until then, Back to the plan and
// Commit plan. A failed commit says why here; pressing Commit plan again retries it.

function plural(count: number, word: string): string {
  return `${String(count)} ${word}${count === 1 ? "" : "s"}`;
}

/** "two Planned and one Ready": each state with its count, as chips. */
function States({ counts }: { counts: ReturnType<typeof commitCounts> }) {
  const states = [
    { count: counts.planned, words: "Planned" },
    { count: counts.ready, words: "Ready" },
    { count: counts.idea, words: "Idea" },
  ].filter((state) => state.count > 0);
  return (
    <>
      {states.map((state, index) => (
        <span key={state.words}>
          {index > 0 && (index === states.length - 1 ? " and " : ", ")}
          {state.count}{" "}
          <StatusChip size="sm" status={state.words === "Ready" ? "passed" : "queued"}>
            {state.words}
          </StatusChip>
        </span>
      ))}
    </>
  );
}

/** How the session's own task ends with the commit. */
function sessionEnd(taskKey: string, proposal: Proposal): ReactNode {
  if (isSessionTaskKey(taskKey)) {
    return (
      <>
        <b className="font-medium">Close the session</b>{" "}
        <span className="font-mono text-xs">{taskKey}</span> as done, pointing at the tasks it
        created
      </>
    );
  }
  if (proposal.subject === "supersede") {
    return (
      <>
        <b className="font-medium">Close</b> <span className="font-mono text-xs">{taskKey}</span> as
        not planned, with a comment linking the tasks created
      </>
    );
  }
  const own = proposal.edit.find((edit) => edit.key.toLowerCase() === taskKey.toLowerCase());
  return (
    <>
      <b className="font-medium">Turn</b> <span className="font-mono text-xs">{taskKey}</span> into
      its plan
      {own?.ready != null && (
        <>
          , marked{" "}
          <StatusChip size="sm" status={own.ready ? "passed" : "queued"}>
            {own.ready ? "Ready" : "Planned"}
          </StatusChip>
        </>
      )}
    </>
  );
}

export function CommitDialog({
  taskKey,
  proposal,
  changes,
  error,
  pending,
  onCommit,
  onClose,
}: {
  taskKey: string;
  proposal: Proposal;
  changes: FileChange[];
  /** Why the last commit failed (the session's `commit_error`, or the request's refusal). */
  error: string | null | undefined;
  pending: boolean;
  onCommit: () => void;
  onClose: () => void;
}) {
  const counts = commitCounts(proposal, taskKey);
  const writes: ReactNode[] = [
    changes.length > 0 ? (
      <>
        <b className="font-medium">Push the spec</b> to the default branch:{" "}
        {changes.map((change, index) => (
          <span key={`${change.repo}:${change.path}`}>
            {index > 0 && ", "}
            <span className="font-mono text-xs">{change.path}</span> (
            {statLabel(diffStat(change.diff))})
          </span>
        ))}
      </>
    ) : (
      <>
        <b className="font-medium">No spec change</b> to push
      </>
    ),
  ];
  if (counts.create > 0) {
    writes.push(
      <>
        <b className="font-medium">Create {plural(counts.create, "task")}</b>:{" "}
        <States counts={counts} />
        {counts.linked && ", linked by their dependencies"}
      </>,
    );
  }
  if (counts.edit > 0)
    writes.push(<b className="font-medium">Edit {plural(counts.edit, "task")}</b>);
  writes.push(sessionEnd(taskKey, proposal));
  return (
    <Dialog title="Commit plan" onClose={onClose} className="max-w-xl">
      <p className="text-sm text-muted-foreground">
        Nothing has reached the repository or the tracker until now. Commit does these in order and
        ends the session.
      </p>
      <ol aria-label="What the commit writes" className="flex flex-col gap-2 text-sm">
        {writes.map((write, index) => (
          // the writes are in a fixed order: their place is their identity
          <li key={index} className="flex gap-3">
            <span className="w-4 pt-0.5 font-mono text-xs font-bold text-sage-ink">
              {index + 1}
            </span>
            <span className="min-w-0 flex-1">{write}</span>
          </li>
        ))}
      </ol>
      {error ? (
        <Callout tone="error" role="alert">
          The commit failed: {error} Press Commit plan to try again.
        </Callout>
      ) : (
        <Callout tone="attention">
          A step that fails stops there and can be retried: creating tasks is safe to repeat.
        </Callout>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="secondary" onClick={onClose}>
          Back to the plan
        </Button>
        <Button writes pending={pending} onClick={onCommit}>
          Commit plan
        </Button>
      </div>
    </Dialog>
  );
}
