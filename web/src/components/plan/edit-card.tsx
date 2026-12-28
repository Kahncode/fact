import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { taskQuery } from "@/api/task-queries";
import { TaskLink } from "@/components/links";
import { CardBadge, ReadyToggle, type CardText } from "@/components/plan/card-parts";
import { Chips, OpenButton, Opened, Shell, type CardProps } from "@/components/plan/proposal-cards";
import { lineDiff, type TaskEdit } from "@/lib/proposal";
import { isMarkedReady } from "@/lib/task-labels";
import { cn } from "@/lib/utils";

// A card of the Tasks tab for an edit of an existing task: its old title struck through, a collapsible diff of its
// body against the task as its tracker has it now, and the same toggle, chips and actions as a task to create.

function BodyDiff({ before, after }: { before: string; after: string }) {
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-xs text-sage-ink">Body diff</summary>
      <pre className="mt-1 overflow-x-auto rounded-md bg-paper-sunken p-2 font-mono text-xs">
        {lineDiff(before, after).map((line, index) => (
          <div
            // a diff's lines repeat: their place is their identity
            key={index}
            className={cn(
              line.change === "added" && "text-status-passed",
              line.change === "removed" && "text-status-failed",
            )}
          >
            {line.change === "added" ? "+ " : line.change === "removed" ? "- " : "  "}
            {line.text}
          </div>
        ))}
      </pre>
    </details>
  );
}

/** Only what the person changed: a field left as it was stays out of the edit, so the commit leaves it alone. */
function changedText(text: CardText, before: CardText): Partial<TaskEdit> {
  const change: Partial<TaskEdit> = {};
  if (text.title !== before.title) change.title = text.title;
  if (text.body !== before.body) change.body = text.body;
  if (text.criteria.join("\n") !== before.criteria.join("\n")) {
    change.acceptance_criteria = text.criteria;
  }
  return change;
}

export function EditCard({
  project,
  edit,
  depth,
  editable,
  pending,
  onChange,
  onRemove,
  onAsk,
}: CardProps & {
  edit: TaskEdit;
  onChange: (change: Partial<TaskEdit>) => void;
  onRemove: () => void;
}) {
  const [open, setOpen] = useState(false);
  const current = useQuery(taskQuery(project, edit.key)).data;
  const body = edit.body ?? current?.body ?? "";
  const criteria = edit.acceptance_criteria ?? current?.acceptance_criteria ?? [];
  const title = edit.title ?? current?.title ?? edit.key;
  const retitled = edit.title && current && current.title !== edit.title;
  const ready = edit.ready ?? (current ? isMarkedReady(current) : false);
  const labels = [...(edit.add_labels ?? []), ...(edit.remove_labels ?? []).map((l) => `-${l}`)];
  return (
    <Shell label={title} depth={depth}>
      <div className="flex flex-wrap items-center gap-2">
        <CardBadge badge="edited" />
        <TaskLink project={project} taskKey={edit.key} />
        <div className="ml-auto">
          <ReadyToggle
            ready={ready}
            disabled={!editable || pending}
            onChange={(value) => {
              onChange({ ready: value });
            }}
          />
        </div>
      </div>
      <p className="flex flex-wrap gap-x-2 font-medium wrap-anywhere">
        {retitled && <s className="text-status-failed">{current.title}</s>}
        <span className={cn(retitled && "text-status-passed")}>{title}</span>
      </p>
      <Chips task={{ labels, priority: edit.priority, depends_on: edit.depends_on }} />
      {edit.body != null && current && <BodyDiff before={current.body} after={edit.body} />}
      <OpenButton
        open={open}
        onToggle={() => {
          setOpen(!open);
        }}
      />
      {open && (
        <Opened
          text={{ title, body, criteria }}
          editable={editable}
          // the form starts from the task as its tracker has it: until that is read, a save would blank it
          canEdit={current !== undefined}
          pending={pending}
          onSave={(text) => {
            onChange(changedText(text, { title, body, criteria }));
          }}
          onAsk={() => {
            onAsk(`About the edit of ${edit.key}: `);
          }}
          onRemove={onRemove}
        />
      )}
    </Shell>
  );
}
