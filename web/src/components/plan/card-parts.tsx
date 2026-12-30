import { useContext, useState, type ReactNode } from "react";

import { MoreActions } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { Writes } from "@/components/read-only";
import { Button } from "@/components/ui/button";
import { StatusChip, Tag } from "@/components/ui/chip";
import { Field, Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Textarea } from "@/components/ui/textarea";
import { ShowChatContext } from "@/lib/chat-head";
import { useSessionCopy } from "@/lib/session-variant";
import type { Status } from "@/lib/status";

// What every card of the Tasks tab shares: its badge, the planned/ready toggle, its chips, its actions and the form
// that edits its title, body and acceptance criteria.

export type Badge = "new" | "edited" | "created" | "drop" | "dropped" | "done";

const BADGE_STATUS: Record<Badge, Status> = {
  new: "passed",
  edited: "waiting",
  created: "passed",
  drop: "queued",
  dropped: "queued",
  done: "passed",
};

/** Whether the card's task is new, an edit of an existing one, created by the commit, or one to close: a small status chip. */
export function CardBadge({ badge }: { badge: Badge }) {
  return (
    <StatusChip size="sm" status={BADGE_STATUS[badge]}>
      {badge}
    </StatusChip>
  );
}

const READY_SEGMENTS = [
  { id: "planned", label: "Planned" },
  { id: "ready", label: "Ready" },
] as const;

/** Planned (`fact:planned`, Backlog) or ready (`fact:ready`, Todo). */
export function ReadyToggle({
  ready,
  disabled,
  onChange,
}: {
  ready: boolean;
  disabled: boolean;
  onChange: (ready: boolean) => void;
}) {
  return (
    <Writes>
      {(readOnly) => (
        <Segmented
          label="Planned or ready"
          segments={READY_SEGMENTS}
          value={ready ? "ready" : "planned"}
          disabled={disabled || readOnly}
          onChange={(value) => {
            if ((value === "ready") !== ready) onChange(value === "ready");
          }}
        />
      )}
    </Writes>
  );
}

/** A label, the priority or a dependency on a card: a tag (DESIGN.md, Components: `Tag`). */
export function Chip({ children }: { children: ReactNode }) {
  return <Tag muted>{children}</Tag>;
}

export function CardActions({
  disabled,
  editDisabled = false,
  onEdit,
  onAsk,
  onRemove,
}: {
  disabled: boolean;
  editDisabled?: boolean;
  /** None: a task to close has nothing to edit. */
  onEdit?: () => void;
  onAsk: () => void;
  onRemove: () => void;
}) {
  const agent = useSessionCopy().agent.toLowerCase();
  const showChat = useContext(ShowChatContext);
  return (
    <div className="flex flex-wrap gap-2">
      {onEdit && (
        <Button
          writes
          size="sm"
          variant="secondary"
          disabled={disabled || editDisabled}
          onClick={onEdit}
        >
          <Icon name="edit" />
          Edit
        </Button>
      )}
      <Button
        writes
        size="sm"
        variant="secondary"
        onClick={() => {
          showChat(); // the question goes in the composer, which the panel hides on a narrow window
          onAsk();
        }}
      >
        <Icon name="ai" />
        Ask the {agent} about this
      </Button>
      <MoreActions size="sm" align="start">
        <Button writes size="sm" variant="destructive" disabled={disabled} onClick={onRemove}>
          <Icon name="delete" />
          Remove
        </Button>
      </MoreActions>
    </div>
  );
}

export interface CardText {
  title: string;
  body: string;
  criteria: string[];
}

/** Edit a card's title, body and acceptance criteria (one per line); Save sends the whole proposal. */
export function CardEditForm({
  text,
  pending,
  onSave,
  onCancel,
}: {
  text: CardText;
  pending: boolean;
  onSave: (text: CardText) => void;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState(text.title);
  const [body, setBody] = useState(text.body);
  const [criteria, setCriteria] = useState(text.criteria.join("\n"));
  return (
    <form
      aria-label="Edit the task"
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        const lines = criteria.split("\n").map((line) => line.trim());
        onSave({ title: title.trim() || text.title, body, criteria: lines.filter(Boolean) });
      }}
    >
      <Field label="Title">
        <Input
          value={title}
          onChange={(e) => {
            setTitle(e.target.value);
          }}
        />
      </Field>
      <Field label="Body">
        <Textarea
          mono
          rows={8}
          value={body}
          onChange={(e) => {
            setBody(e.target.value);
          }}
        />
      </Field>
      <Field label="Acceptance criteria" help="One criterion per line.">
        <Textarea
          rows={3}
          value={criteria}
          onChange={(e) => {
            setCriteria(e.target.value);
          }}
        />
      </Field>
      <div className="flex gap-2">
        <Button type="submit" size="sm" pending={pending}>
          <Icon name="done" />
          Save
        </Button>
        <Button type="button" size="sm" variant="secondary" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
