import { useState, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

// What every card of the Tasks tab shares: its badge, the planned/ready toggle, its chips, its actions and the form
// that edits its title, body and acceptance criteria.

export type Badge = "new" | "edited" | "created";

const BADGE_CLASSES: Record<Badge, string> = {
  new: "border-sage-ink/40 text-sage-ink",
  edited: "border-status-waiting/50 text-status-waiting",
  created: "border-status-passed/50 text-status-passed",
};

export function CardBadge({ badge, href }: { badge: Badge; href?: string | undefined }) {
  const classes = cn("rounded-full border px-2 py-0.5 text-xs", BADGE_CLASSES[badge]);
  return href ? (
    <a href={href} className={cn(classes, "hover:underline")}>
      {badge}
    </a>
  ) : (
    <span className={classes}>{badge}</span>
  );
}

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
  const option = (label: string, value: boolean) => (
    <button
      type="button"
      aria-pressed={ready === value}
      disabled={disabled}
      onClick={() => {
        if (ready !== value) onChange(value);
      }}
      className={cn(
        "px-2 text-xs first:rounded-l-md last:rounded-r-md disabled:opacity-60",
        ready === value ? "bg-paper-sunken font-medium text-ink" : "text-ink-muted hover:text-ink",
      )}
    >
      {label}
    </button>
  );
  return (
    <div role="group" aria-label="Planned or ready" className="flex h-6 rounded-md border bg-card">
      {option("Planned", false)}
      {option("Ready", true)}
    </div>
  );
}

export function Chip({ children }: { children: ReactNode }) {
  return (
    <span className="rounded-md bg-paper-sunken px-1.5 py-0.5 font-mono text-xs text-ink-muted">
      {children}
    </span>
  );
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
  onEdit: () => void;
  onAsk: () => void;
  onRemove: () => void;
}) {
  return (
    <div className="flex flex-wrap gap-2">
      <Button size="sm" variant="secondary" disabled={disabled || editDisabled} onClick={onEdit}>
        <Icon name="edit" />
        Edit
      </Button>
      <Button size="sm" variant="secondary" onClick={onAsk}>
        <Icon name="ai" />
        Ask the planner about this
      </Button>
      <Button size="sm" variant="ghost" disabled={disabled} onClick={onRemove}>
        <Icon name="delete" />
        Remove
      </Button>
    </div>
  );
}

export interface CardText {
  title: string;
  body: string;
  criteria: string[];
}

const fieldClass = "w-full rounded-md border bg-card p-2 text-sm";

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
      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Title
        <input
          className={fieldClass}
          value={title}
          onChange={(e) => {
            setTitle(e.target.value);
          }}
        />
      </label>
      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Body
        <textarea
          className={cn(fieldClass, "font-mono")}
          rows={8}
          value={body}
          onChange={(e) => {
            setBody(e.target.value);
          }}
        />
      </label>
      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Acceptance criteria, one per line
        <textarea
          className={fieldClass}
          rows={3}
          value={criteria}
          onChange={(e) => {
            setCriteria(e.target.value);
          }}
        />
      </label>
      <div className="flex gap-2">
        <Button type="submit" size="sm" pending={pending}>
          Save
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
