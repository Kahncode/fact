import { useQuery } from "@tanstack/react-query";

import { taskQuery } from "@/api/task-queries";
import { TaskLink } from "@/components/links";
import { CardBadge, ReadyToggle, type CardText } from "@/components/plan/card-parts";
import {
  CardDetails,
  Chips,
  Opened,
  Shell,
  type CardProps,
} from "@/components/plan/proposal-cards";
import { lineDiff, type DiffLine, type TaskEdit } from "@/lib/proposal";
import { isMarkedReady } from "@/lib/task-labels";
import { cn } from "@/lib/utils";

// A card of the Tasks tab for an edit of an existing task: its old title struck through, the same toggle,
// chips and actions as a task to create, and its details, where a changed body is its diff against the task as its
// tracker has it now, the lines it adds and removes counted on the closed row.

const LINE_CLASSES = {
  added: "bg-status-passed/14",
  removed: "bg-status-failed/12 text-muted-foreground line-through",
  same: "",
} as const;

/** The whole body as its source, its added lines on a green tint, its removed ones struck through on a red one. */
function BodyDiff({ lines }: { lines: DiffLine[] }) {
  return (
    <div className="text-sm wrap-anywhere whitespace-pre-wrap">
      {lines.map((line, index) => (
        // a diff's lines repeat: their place is their identity
        <div key={index} className={cn("rounded-sm px-1.5", LINE_CLASSES[line.change])}>
          {line.text || " "}
        </div>
      ))}
    </div>
  );
}

/** How many lines of the body an edit adds and removes, on the closed Details row. */
function BodyStat({ lines }: { lines: DiffLine[] }) {
  const count = (change: DiffLine["change"]) =>
    lines.filter((line) => line.change === change).length;
  return (
    <span className="flex gap-1.5 font-mono text-xs">
      <span className="text-status-passed">+{count("added")}</span>
      <span className="text-status-failed">−{count("removed")}</span>
    </span>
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
  const current = useQuery(taskQuery(project, edit.key)).data;
  const body = edit.body ?? current?.body ?? "";
  const criteria = edit.acceptance_criteria ?? current?.acceptance_criteria ?? [];
  const title = edit.title ?? current?.title ?? edit.key;
  const retitled = edit.title && current && current.title !== edit.title;
  const bodyLines =
    edit.body != null && current && edit.body !== current.body
      ? lineDiff(current.body, edit.body)
      : undefined;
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
      <CardDetails value={bodyLines && <BodyStat lines={bodyLines} />}>
        <Opened
          text={{ title, body, criteria }}
          bodyDiff={bodyLines && <BodyDiff lines={bodyLines} />}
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
      </CardDetails>
    </Shell>
  );
}
