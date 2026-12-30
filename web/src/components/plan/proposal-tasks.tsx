import { useEditProposal } from "@/api/planning-queries";
import { TaskLink } from "@/components/links";
import { CloseCard } from "@/components/plan/close-card";
import { EditCard } from "@/components/plan/edit-card";
import { CreateCard } from "@/components/plan/proposal-cards";
import { Empty } from "@/components/states";
import { ActionError } from "@/components/ui/action-error";
import {
  proposalRows,
  removeClose,
  removeEdit,
  removeTask,
  taskCount,
  updateEdit,
  updateTask,
  type Applied,
  type Proposal,
} from "@/lib/proposal";
import { useSessionCopy } from "@/lib/session-variant";

// The planning view's Tasks tab (docs/spec/ui-chats.md, Planning view): the proposed tasks as cards
// (DESIGN.md, Components: `ProposalCard`), indented under their parent, each new or edited, with its planned/ready
// toggle, chips, and its body with Edit, Ask the agent about this and Remove, then a card per task to close. Every change stores the whole proposal
// through the `edit` action; the planner hears of it on its next turn. Once committed, the cards link the tasks created.

/** A committed session's Tasks tab with no proposal at hand: the tasks its commit created, edited and closed. */
function CommittedTasks({ project, written }: { project: string; written: Applied }) {
  const groups = [
    { label: "Created", keys: Object.values(written.created) },
    { label: "Edited", keys: written.edited },
    { label: "Closed", keys: written.closed },
  ].filter((group) => group.keys.length > 0);
  return (
    <div className="flex flex-col gap-3 text-sm">
      {groups.map((group) => (
        <section key={group.label} aria-label={group.label} className="flex flex-col gap-1">
          <p className="text-xs font-medium text-muted-foreground">{group.label}</p>
          <ul className="flex flex-col gap-1">
            {group.keys.map((key) => (
              <li key={key}>
                <TaskLink project={project} taskKey={key} />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

/** What the commit does with the session's own task (docs/spec/planning-sessions.md, A plan), after its cards. */
function SubjectLine({
  project,
  sessionKey,
  proposal,
}: {
  project: string;
  sessionKey: string;
  proposal: Proposal;
}) {
  const task = <TaskLink project={project} taskKey={sessionKey} />;
  const answer = proposal.answer?.action;
  const said = {
    stays: <>The commit leaves {task} as it is: its hold or its gate still waits for an answer.</>,
    goes_on: proposal.gate_answer ? (
      <>The commit also sends your answer to the gate {task} waits at.</>
    ) : (
      answer && (
        <>
          The commit also answers {task}: {ANSWERED[answer]}
        </>
      )
    ),
    waits: (
      <>
        The commit makes {task} wait for the tasks created: its hold is released, a run waiting at a
        gate ends, and it starts again once they are done.
      </>
    ),
    updated: undefined, // its edit's card says it
    replaced: (
      <>
        The commit closes {task} as not planned, with a comment linking the tasks created, stops a
        run waiting at a gate and closes its open PRs. Its branch stays.
      </>
    ),
  }[proposal.subject ?? "updated"];
  return said ? <p className="text-xs text-muted-foreground">{said}</p> : null;
}

const ANSWERED = {
  reschedule: "Reschedule, with the instructions above.",
  done: "Done.",
  drop: "Drop, closing it as not planned.",
} as const;

export function ProposalTasks({
  project,
  runId,
  sessionKey,
  proposal,
  written,
  editable,
  onAsk,
}: {
  project: string;
  runId: string;
  /** The session's own task (a gate's chat's: the gated run's), which the commit's subject says what becomes of. */
  sessionKey: string;
  proposal: Proposal | undefined;
  /** The run's `tasks` output: what its commit wrote. */
  written: Applied | undefined;
  /** The session waits for the person: only then can the proposal change. */
  editable: boolean;
  onAsk: (about: string) => void;
}) {
  const edit = useEditProposal(runId);
  const agent = useSessionCopy().agent.toLowerCase();
  if (!proposal || taskCount(proposal) === 0) {
    if (written) return <CommittedTasks project={project} written={written} />;
    return (
      <Empty title="No proposal yet" sketch="seedling" size="section">
        Questions first.
      </Empty>
    );
  }
  const save = (next: Proposal) => {
    edit.mutate(next);
  };
  return (
    <div className="flex flex-col gap-3">
      {editable && (
        <p className="text-xs text-muted-foreground">
          Your edits reach the {agent} with your next message.
        </p>
      )}
      <ActionError error={edit.error} what="store the edit" />
      <ul aria-label="Proposed tasks" className="flex flex-col gap-2">
        {proposalRows(proposal).map((row) =>
          row.proposalRowType === "create" ? (
            <CreateCard
              key={row.task.ref}
              project={project}
              task={row.task}
              createdKey={written?.created[row.task.ref]}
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
          ) : row.proposalRowType === "close" ? (
            <CloseCard
              key={row.close.key}
              project={project}
              close={row.close}
              committed={written?.closed.includes(row.close.key) ?? false}
              editable={editable}
              pending={edit.isPending}
              onAsk={onAsk}
              onRemove={() => {
                save(removeClose(proposal, row.close.key));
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
      <SubjectLine project={project} sessionKey={sessionKey} proposal={proposal} />
    </div>
  );
}
