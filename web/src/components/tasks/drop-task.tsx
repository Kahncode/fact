import { TASK_WORDS } from "@/lib/answer-words";
import { useState, type KeyboardEvent, type SyntheticEvent } from "react";

import { LIMITS } from "@/api/limits";
import { useDropTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { DiscardPlan } from "@/components/needs-you/discard-plan";
import { Writes } from "@/components/read-only";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/input";
import { CARD } from "@/components/ui/surface";
import { Textarea } from "@/components/ui/textarea";
import { enterSubmits } from "@/lib/enter-submits";
import { overLimit } from "@/lib/limits";
import { cn } from "@/lib/utils";

// Drop (docs/spec/ui-tasks.md, Drop): a person closes a task they will not do, as not planned, from its
// page or a filed idea's inbox item. The destructive button opens a form under it, as Stop does: an optional note and
// Drop (Enter drops: `enterSubmits`). No confirmation dialog: nothing is deleted, and the tracker can reopen it; but
// on the card of a task whose chat holds a plan, which dropping discards (`discardsPlan`).

/** The Drop button: it opens the form (`DropForm`); a reader sees it disabled with the read-only tooltip. */
export function DropButton({ onClick, size }: { onClick: () => void; size?: "sm" }) {
  return (
    <Button writes variant="destructive" size={size} onClick={onClick}>
      <Icon name={TASK_WORDS.drop.icon} />
      {TASK_WORDS.drop.label}
    </Button>
  );
}

/** Drop's form: the optional note fact[bot]'s comment adds, then Drop; `onDone` once the task is dropped. */
export function DropForm({
  project,
  taskKey,
  discardsPlan = false,
  onDone,
  onCancel,
}: {
  project: string;
  taskKey: string;
  /** The task's chat holds a plan, which dropping discards: Drop asks to confirm first. */
  discardsPlan?: boolean;
  onDone: () => void;
  onCancel: () => void;
}) {
  const drop = useDropTask(project);
  const [note, setNote] = useState("");
  const [confirming, setConfirming] = useState(false);
  const send = () => {
    drop.mutate(
      { key: taskKey, note: note.trim() },
      {
        onSuccess: onDone,
        onSettled: () => {
          setConfirming(false);
        },
      },
    );
  };
  const submit = (event?: SyntheticEvent) => {
    event?.preventDefault();
    if (overLimit(note, LIMITS.DropIn.note) || drop.isPending) return;
    if (discardsPlan) setConfirming(true);
    else send();
  };
  const keyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (!enterSubmits(event)) return;
    event.preventDefault();
    submit();
  };
  const form = (
    <form aria-label="Drop task" onSubmit={submit} className={cn(CARD, "flex flex-col gap-2 p-3")}>
      <Field
        label="Reason (optional)"
        help="fact closes the task as not planned, with your reason in its comment."
        limit={{ value: note, max: LIMITS.DropIn.note }}
      >
        <Writes className="flex w-full flex-col">
          {(readOnly) => (
            <Textarea
              value={note}
              disabled={readOnly}
              autoFocus
              rows={2}
              placeholder="Done elsewhere, out of scope, a duplicate…"
              onChange={(event) => {
                setNote(event.target.value);
              }}
              onKeyDown={keyDown}
            />
          )}
        </Writes>
      </Field>
      <ActionError error={drop.error} />
      <div className="flex gap-2">
        <Button
          writes
          type="submit"
          variant="destructive"
          size="sm"
          disabled={overLimit(note, LIMITS.DropIn.note)}
          pending={drop.isPending}
        >
          <Icon name="drop" />
          Drop
        </Button>
        <Button type="button" variant="secondary" size="sm" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
  return (
    <>
      {form}
      {confirming && (
        <DiscardPlan
          action="Drop"
          runFollows={false}
          pending={drop.isPending}
          onConfirm={send}
          onCancel={() => {
            setConfirming(false);
          }}
        />
      )}
    </>
  );
}
