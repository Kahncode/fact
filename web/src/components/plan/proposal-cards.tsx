import { useState, type ReactNode } from "react";

import { TaskLink } from "@/components/links";
import { Markdown } from "@/components/markdown";
import {
  CardActions,
  CardBadge,
  CardEditForm,
  Chip,
  ReadyToggle,
  type CardText,
} from "@/components/plan/card-parts";
import { MoreKeys } from "@/components/tasks/more-keys";
import { Button } from "@/components/ui/button";
import { StatusChip } from "@/components/ui/chip";
import { CARD } from "@/components/ui/surface";
import type { ProposedTask } from "@/lib/proposal";
import { foldKeys, KEYS_ON_LINE } from "@/lib/task-waits";
import { cn } from "@/lib/utils";

// One card of the Tasks tab: a task to create (new, or created once committed, with its link); an edit of an existing
// task is `EditCard`. Each has the planned/ready toggle (a human task, a step only a person can take, says so instead:
// it is never ready), its
// labels, priority and dependencies as chips, and opens to its body and acceptance criteria with Edit, Ask the planner
// about this and Remove. A change sends the whole proposal at once; the planner hears of it on its next turn.

export interface CardProps {
  project: string;
  depth: number;
  /** The step waits for the person: only then can the proposal change. */
  editable: boolean;
  pending: boolean;
  onAsk: (about: string) => void;
}

function Body({ body, criteria }: { body: string; criteria: string[] }) {
  return (
    <div className="flex flex-col gap-2">
      {body.trim() ? (
        <Markdown text={body} reading={false} />
      ) : (
        <p className="text-sm text-muted-foreground">No body.</p>
      )}
      {criteria.length > 0 && (
        <div className="text-sm">
          <p className="font-medium">Acceptance criteria</p>
          <ul className="list-disc pl-5">
            {criteria.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function Shell({
  label,
  depth,
  children,
}: {
  label: string;
  depth: number;
  children: ReactNode;
}) {
  return (
    <li
      aria-label={label}
      style={{ marginLeft: `${String(depth * 1.5)}rem` }}
      className={cn(CARD, "flex flex-col gap-2 p-3")}
    >
      {children}
    </li>
  );
}

export function Opened({
  text,
  editable,
  canEdit = true,
  pending,
  onSave,
  onAsk,
  onRemove,
}: {
  text: CardText;
  editable: boolean;
  /** Edit is off until what the form starts from is known. */
  canEdit?: boolean;
  pending: boolean;
  onSave: (text: CardText) => void;
  onAsk: () => void;
  onRemove: () => void;
}) {
  const [editing, setEditing] = useState(false);
  if (editing) {
    return (
      <CardEditForm
        text={text}
        pending={pending}
        onSave={(next) => {
          onSave(next);
          setEditing(false);
        }}
        onCancel={() => {
          setEditing(false);
        }}
      />
    );
  }
  return (
    <>
      <Body body={text.body} criteria={text.criteria} />
      <CardActions
        disabled={!editable}
        editDisabled={!canEdit}
        onEdit={() => {
          setEditing(true);
        }}
        onAsk={onAsk}
        onRemove={onRemove}
      />
    </>
  );
}

export function OpenButton({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  return (
    <Button
      type="button"
      variant="tertiary"
      size="sm"
      aria-expanded={open}
      onClick={onToggle}
      className="self-start"
    >
      {open ? "Hide details" : "Details"}
    </Button>
  );
}

export function CreateCard({
  project,
  task,
  createdKey,
  depth,
  editable,
  pending,
  onChange,
  onRemove,
  onAsk,
}: CardProps & {
  task: ProposedTask;
  /** Its key once the commit created it. */
  createdKey: string | undefined;
  onChange: (change: Partial<ProposedTask>) => void;
  onRemove: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Shell label={task.title} depth={depth}>
      <div className="flex flex-wrap items-center gap-2">
        {createdKey ? (
          <>
            <CardBadge badge="created" />
            <TaskLink project={project} taskKey={createdKey} />
          </>
        ) : (
          <CardBadge badge="new" />
        )}
        <div className="ml-auto">
          {task.human ? (
            <StatusChip size="sm" status="waiting">
              for a person
            </StatusChip>
          ) : (
            <ReadyToggle
              ready={Boolean(task.ready)}
              disabled={!editable || pending}
              onChange={(ready) => {
                onChange({ ready });
              }}
            />
          )}
        </div>
      </div>
      <p className="font-medium wrap-anywhere">{task.title}</p>
      <Chips task={task} />
      <OpenButton
        open={open}
        onToggle={() => {
          setOpen(!open);
        }}
      />
      {open && (
        <Opened
          text={{
            title: task.title,
            body: task.body ?? "",
            criteria: task.acceptance_criteria ?? [],
          }}
          editable={editable}
          pending={pending}
          onSave={(text) => {
            onChange({ title: text.title, body: text.body, acceptance_criteria: text.criteria });
          }}
          onAsk={() => {
            onAsk(`About "${task.title}" (${task.ref}): `);
          }}
          onRemove={onRemove}
        />
      )}
    </Shell>
  );
}

export function Chips({
  task,
}: {
  task: {
    labels?: string[] | undefined;
    priority?: string | null | undefined;
    depends_on?: string[] | undefined;
  };
}) {
  const labels = task.labels ?? [];
  const deps = task.depends_on ?? [];
  if (labels.length === 0 && !task.priority && deps.length === 0) return null;
  const { shown, rest } = foldKeys(deps, KEYS_ON_LINE);
  return (
    <div className="flex flex-wrap items-center gap-1">
      {labels.map((label) => (
        <Chip key={label}>{label}</Chip>
      ))}
      {task.priority && <Chip>priority:{task.priority}</Chip>}
      {shown.map((dep) => (
        <Chip key={dep}>after {dep}</Chip>
      ))}
      <MoreKeys keys={rest} renderKey={(dep) => dep}>
        {(words) => <Chip>{words}</Chip>}
      </MoreKeys>
    </div>
  );
}
