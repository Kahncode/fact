import { useState, type KeyboardEvent, type SyntheticEvent } from "react";

import { useDropTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { Writes } from "@/components/read-only";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/input";
import { CARD } from "@/components/ui/surface";
import { Textarea } from "@/components/ui/textarea";
import { INSTRUCTIONS_MAX_CHARS, tooLong } from "@/lib/next-run-instructions";
import { cn } from "@/lib/utils";

// Drop (docs/spec/11-ui-and-notifications.md, Drop): a person closes a task they will not do, as not planned, from its
// page or a filed idea's inbox item. The destructive button opens a form under it, as Stop does: an optional note and
// Drop (Enter drops). No confirmation dialog: nothing is deleted, and the tracker can reopen it.

/** The Drop button: it opens the form (`DropForm`); a reader sees it disabled with the read-only tooltip. */
export function DropButton({ onClick, size }: { onClick: () => void; size?: "sm" }) {
  return (
    <Button writes variant="destructive" size={size} onClick={onClick}>
      <Icon name="drop" />
      Drop
    </Button>
  );
}

/** Drop's form: the optional note fact[bot]'s comment adds, then Drop; `onDone` once the task is dropped. */
export function DropForm({
  project,
  taskKey,
  onDone,
  onCancel,
}: {
  project: string;
  taskKey: string;
  onDone: () => void;
  onCancel: () => void;
}) {
  const drop = useDropTask(project);
  const [note, setNote] = useState("");
  const submit = (event?: SyntheticEvent) => {
    event?.preventDefault();
    if (tooLong(note) || drop.isPending) return;
    drop.mutate({ key: taskKey, note: note.trim() }, { onSuccess: onDone });
  };
  const keyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    submit();
  };
  return (
    <form aria-label="Drop task" onSubmit={submit} className={cn(CARD, "flex flex-col gap-2 p-3")}>
      <Field
        label="Reason (optional)"
        help="fact closes the task as not planned, with your reason in its comment."
        error={
          tooLong(note)
            ? `Too long: ${INSTRUCTIONS_MAX_CHARS.toLocaleString("en-US")} characters at most, this has ${note.length.toLocaleString("en-US")}.`
            : undefined
        }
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
      {drop.error && (
        <p role="alert" className="text-sm text-status-failed">
          {drop.error.message}
        </p>
      )}
      <div className="flex gap-2">
        <Button
          writes
          type="submit"
          variant="destructive"
          size="sm"
          disabled={tooLong(note)}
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
}
