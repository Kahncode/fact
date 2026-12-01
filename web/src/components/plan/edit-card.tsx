import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { taskQuery } from "@/api/task-queries";
import { CardBadge, ReadyToggle } from "@/components/plan/card-parts";
import { Chips, OpenButton, Opened, Shell, type CardProps } from "@/components/plan/proposal-cards";
import { lineDiff, type TaskEdit } from "@/lib/proposal";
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
              line.kind === "added" && "text-status-passed",
              line.kind === "removed" && "text-status-failed",
            )}
          >
            {line.kind === "added" ? "+ " : line.kind === "removed" ? "- " : "  "}
            {line.text}
          </div>
        ))}
      </pre>
    </details>
  );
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
  const title = edit.title ?? current?.title ?? edit.key;
  const ready = edit.ready ?? current?.labels.includes("fact:ready") ?? false;
  const labels = [...(edit.add_labels ?? []), ...(edit.remove_labels ?? []).map((l) => `-${l}`)];
  return (
    <Shell label={title} depth={depth}>
      <div className="flex flex-wrap items-center gap-2">
        <CardBadge badge="edited" />
        <Link
          to="/projects/$project/tasks/$key"
          params={{ project, key: edit.key }}
          className="font-mono text-xs hover:underline"
        >
          {edit.key}
        </Link>
        <span className="flex min-w-0 flex-1 flex-wrap gap-x-2 font-medium">
          {edit.title && current && current.title !== edit.title && (
            <s className="text-muted-foreground">{current.title}</s>
          )}
          <span>{title}</span>
        </span>
        <ReadyToggle
          ready={ready}
          disabled={!editable || pending}
          onChange={(value) => {
            onChange({ ready: value });
          }}
        />
      </div>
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
          text={{
            title,
            body: edit.body ?? current?.body ?? "",
            criteria: edit.acceptance_criteria ?? current?.acceptance_criteria ?? [],
          }}
          editable={editable}
          pending={pending}
          onSave={(text) => {
            onChange({ title: text.title, body: text.body, acceptance_criteria: text.criteria });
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
