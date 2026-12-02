import type { Schemas } from "@/api/client";
import { useSetTaskLabels, type LabelsChange } from "@/api/task-label-queries";
import { Writes } from "@/components/read-only";
import { None, Section } from "@/components/tasks/sidebar-section";
import { Priority } from "@/components/tasks/task-bits";
import { Tag } from "@/components/ui/chip";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";

type Detail = Schemas["TaskDetail"];

// fact's labels on a task page's sidebar (`12-integrations.md`, Labels): Ready, Priority, Type and Complexity, each
// edited in place on an open issue (`useSetTaskLabels`), then the labels these do not show. A scheduled task keeps them
// in its schedule, so its are read-only.

const PRIORITIES = ["urgent", "high", "medium", "low"] as const;
const TYPES = ["feature", "bug", "chore"] as const;
const COMPLEXITIES = ["trivial", "standard", "complex"] as const;
/** The labels the fields show; `type:epic` is not a work type, so it stays with the others. */
const SHOWN = /^(fact:ready|fact:planned|priority:|complexity:|type:(?!epic$))/i;

function canEdit(task: Detail): boolean {
  return task.key.startsWith("gh:") && task.state !== "closed";
}

/** A field's value as the UI's one dropdown (`Select`), filling the sidebar's column. */
function Choice<T extends string>({
  name,
  value,
  options,
  onChange,
  disabled,
  urgent = false,
}: {
  name: string;
  /** The task's value, as the API reads it; one of `options` once known. */
  value: string;
  options: readonly T[];
  onChange: (value: T) => void;
  disabled: boolean;
  urgent?: boolean;
}) {
  return (
    <Writes className="flex w-full">
      {(readOnly) => (
        <Select
          aria-label={name}
          value={value}
          disabled={disabled || readOnly}
          onChange={(event) => {
            const picked = options.find((option) => option === event.target.value);
            if (picked) onChange(picked);
          }}
          danger={urgent}
          className="w-full"
        >
          {options.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </Select>
      )}
    </Writes>
  );
}

function ReadySwitch({
  ready,
  onChange,
  disabled,
}: {
  ready: boolean;
  onChange: (ready: boolean) => void;
  disabled: boolean;
}) {
  return (
    <Writes className="flex w-full">
      {(readOnly) => (
        <Switch
          checked={ready}
          aria-label="Ready"
          disabled={disabled || readOnly}
          onChange={() => {
            onChange(!ready);
          }}
          className="w-full gap-2"
        >
          <span>
            {ready ? "Ready" : "Planned"}
            <span className="text-xs text-muted-foreground">
              {ready ? " · the scheduler may start it" : " · not approved yet"}
            </span>
          </span>
        </Switch>
      )}
    </Writes>
  );
}

function Labels({ labels }: { labels: readonly string[] }) {
  if (labels.length === 0) return <None />;
  return (
    <ul aria-label="Labels" className="flex flex-wrap gap-1">
      {labels.map((label) => (
        <li key={label}>
          <Tag>{label}</Tag>
        </li>
      ))}
    </ul>
  );
}

function EditableFields({ project, task }: { project: string; task: Detail }) {
  const set = useSetTaskLabels(project, task.key);
  const change = (fields: LabelsChange) => {
    set.mutate(fields);
  };
  const ready = task.labels.some((label) => label.toLowerCase() === "fact:ready");
  const busy = set.isPending;
  return (
    <>
      <Section term="Ready">
        <ReadySwitch
          ready={ready}
          disabled={busy}
          onChange={(on) => {
            change({ ready: on });
          }}
        />
      </Section>
      <Section term="Priority">
        <span className="flex flex-col gap-1">
          <Choice
            name="Priority"
            value={task.priority}
            options={PRIORITIES}
            disabled={busy}
            urgent={task.priority === "urgent" || task.priority === "high"}
            onChange={(priority) => {
              change({ priority });
            }}
          />
          {task.effective_priority && task.effective_priority !== task.priority && (
            <span className="text-xs text-muted-foreground">
              → {task.effective_priority} from a task waiting on it
            </span>
          )}
        </span>
      </Section>
      <Section term="Type">
        <Choice
          name="Type"
          value={task.type}
          options={TYPES}
          disabled={busy}
          onChange={(type) => {
            change({ type });
          }}
        />
      </Section>
      <Section term="Complexity">
        <Choice
          name="Complexity"
          value={task.complexity}
          options={COMPLEXITIES}
          disabled={busy}
          onChange={(complexity) => {
            change({ complexity });
          }}
        />
        {set.error && (
          <p role="alert" className="text-sm text-status-failed">
            {set.error.message}
          </p>
        )}
      </Section>
      <Section term="Other labels">
        <Labels labels={task.labels.filter((label) => !SHOWN.test(label))} />
      </Section>
    </>
  );
}

/** The task's fact labels: editable on an open issue, else as they are. */
export function TaskFields({ project, task }: { project: string; task: Detail }) {
  if (canEdit(task)) return <EditableFields project={project} task={task} />;
  return (
    <>
      <Section term="Labels">
        <Labels labels={task.labels} />
      </Section>
      <Section term="Priority">
        <Priority task={task} />
      </Section>
      <Section term="Type">{task.type}</Section>
      <Section term="Complexity">{task.complexity}</Section>
    </>
  );
}
