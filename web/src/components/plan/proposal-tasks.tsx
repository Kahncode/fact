import type { Schemas } from "@/api/client";
import { useApply, useEditProposal } from "@/api/planning-queries";
import { Icon } from "@/components/icons";
import { TaskLink } from "@/components/links";
import { EditCard } from "@/components/plan/edit-card";
import { CreateCard } from "@/components/plan/proposal-cards";
import { Empty } from "@/components/states";
import { Button } from "@/components/ui/button";
import {
  applyCounts,
  applyLabel,
  asApplied,
  asProposal,
  proposalRows,
  removeEdit,
  removeTask,
  updateEdit,
  updateTask,
  type Applied,
  type Proposal,
} from "@/lib/proposal";

// The planning view's Tasks tab (docs/spec/11-ui-and-notifications.md, Planning view): the proposed tree as an
// indented list of cards, under Apply, which counts what it will do. Apply has fact write the proposal through the
// task source; it can be used several times. The proposal changes only while the step waits for the person.

type Session = Schemas["SessionStatus"];

/** A finished run's Tasks tab with no proposal at hand: the tasks its Applies created and edited. */
function AppliedTasks({ project, applied }: { project: string; applied: Applied }) {
  const created = Object.values(applied.created);
  return (
    <div className="flex flex-col gap-3 text-sm">
      {created.length > 0 && (
        <section aria-label="Created" className="flex flex-col gap-1">
          <p className="font-medium">Created</p>
          <ul className="flex flex-col gap-1">
            {created.map((key) => (
              <li key={key}>
                <TaskLink project={project} taskKey={key} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {applied.edited.length > 0 && (
        <section aria-label="Edited" className="flex flex-col gap-1">
          <p className="font-medium">Edited</p>
          <ul className="flex flex-col gap-1">
            {applied.edited.map((key) => (
              <li key={key}>
                <TaskLink project={project} taskKey={key} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

export function ProposalTasks({
  project,
  runId,
  session,
  finished,
  result,
  onAsk,
}: {
  project: string;
  runId: string;
  /** The session as last read: once the run finished, the last read of this visit, if any. */
  session: Session | undefined;
  finished: boolean;
  /** The run's `tasks` output: what its Applies wrote. */
  result: unknown;
  onAsk: (about: string) => void;
}) {
  const edit = useEditProposal(runId);
  const apply = useApply(runId);
  const proposal = asProposal(session?.output);
  const applied = asApplied(session?.applied) ?? asApplied(result);
  const editable = !finished && session?.state === "waiting";
  if (!proposal || proposal.create.length + proposal.edit.length === 0) {
    if (finished && applied) return <AppliedTasks project={project} applied={applied} />;
    return (
      <Empty title="No proposal yet" sketch="seedling">
        The planner proposes the tasks once the open questions that shape the work are answered.
      </Empty>
    );
  }
  const save = (next: Proposal) => {
    edit.mutate(next);
  };
  const counts = applyCounts(proposal, applied);
  const error = edit.error ?? apply.error;
  return (
    <div className="flex flex-col gap-3">
      {!finished && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">
            Your edits reach the planner with your next message.
          </p>
          <Button
            writes
            disabled={!editable || !session.can_apply || edit.isPending}
            pending={apply.isPending || session?.state === "applying"}
            onClick={() => {
              apply.mutate();
            }}
          >
            <Icon name="ready" />
            {applyLabel(counts)}
          </Button>
        </div>
      )}
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error.message}
        </p>
      )}
      <ul aria-label="Proposed tasks" className="flex flex-col gap-2">
        {proposalRows(proposal).map((row) =>
          row.proposalRowType === "create" ? (
            <CreateCard
              key={row.task.ref}
              project={project}
              task={row.task}
              createdKey={applied?.created[row.task.ref]}
              depth={row.depth}
              editable={editable}
              pending={edit.isPending}
              onAsk={onAsk}
              onChange={(change) => {
                save(updateTask(proposal, row.task.ref, change));
              }}
              onRemove={() => {
                save(removeTask(proposal, row.task.ref));
              }}
            />
          ) : (
            <EditCard
              key={row.edit.key}
              project={project}
              edit={row.edit}
              depth={row.depth}
              editable={editable}
              pending={edit.isPending}
              onAsk={onAsk}
              onChange={(change) => {
                save(updateEdit(proposal, row.edit.key, change));
              }}
              onRemove={() => {
                save(removeEdit(proposal, row.edit.key));
              }}
            />
          ),
        )}
      </ul>
    </div>
  );
}
