import type { Schemas } from "@/api/client";
import { useSetTaskLabels, type LabelsChange } from "@/api/task-label-queries";
import { useMarkPlanned, useMarkReady } from "@/api/task-queries";
import { Writes } from "@/components/read-only";
import { None, Section } from "@/components/tasks/sidebar-section";
import { Priority } from "@/components/tasks/task-bits";
import { Tag } from "@/components/ui/chip";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { isHumanTask, shownType } from "@/lib/task-labels";
import { isScheduleOff } from "@/lib/task-status";

type Detail = Schemas["TaskDetail"];

// fact's labels on a task page's sidebar (`docs/spec/task-tracker.md`, Labels): Ready, Priority, Type and Complexity,
// each edited in place on an open issue (`useSetTaskLabels`), then the labels these do not show. A scheduled task keeps
// them in its schedule, so its are read-only but for Ready, its switch (Mark ready and Mark planned).

const PRIORITIES = ["urgent", "high", "medium", "low"] as const;
const TYPES = ["feature", "bug", "chore"] as const;
const COMPLEXITIES = ["trivial", "standard", "complex"] as const;
/** The labels the fields show; `type:epic` is not a type a task shows, so it stays with the others. */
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

const ISSUE_HINTS = { ready: "the scheduler may start it", planned: "not approved yet" };
const SCHEDULE_HINTS = { ready: "runs when it fires", planned: "its fires are ignored" };

function ReadySwitch({
  ready,
  onChange,
  disabled,
  hints = ISSUE_HINTS,
}: {
  ready: boolean;
  onChange: (ready: boolean) => void;
  disabled: boolean;
  hints?: { ready: string; planned: string };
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
              {` · ${ready ? hints.ready : hints.planned}`}
            </span>
          </span>
        </Switch>
      )}
    </Writes>
  );
}

/** The labels no field above shows. */
function OtherLabels({ labels }: { labels: readonly string[] }) {
  const others = labels.filter((label) => !SHOWN.test(label));
  return (
    <Section term="Other labels">
      {others.length === 0 ? (
        <None />
      ) : (
        <ul aria-label="Labels" className="flex flex-wrap gap-1">
          {others.map((label) => (
            <li key={label}>
              <Tag>{label}</Tag>
            </li>
          ))}
        </ul>
      )}
    </Section>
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
        {isHumanTask(task) ? (
          "human"
        ) : (
          <Choice
            name="Type"
            value={task.type}
            options={TYPES}
            disabled={busy}
            onChange={(type) => {
              change({ type });
            }}
          />
        )}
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
      <OtherLabels labels={task.labels} />
    </>
  );
}

/** A scheduled task's switch: Mark planned turns it off (its fires are ignored), Mark ready on again. */
function ScheduleReady({ project, task }: { project: string; task: Detail }) {
  const ready = useMarkReady(project);
  const planned = useMarkPlanned(project);
  const error = ready.error ?? planned.error;
  return (
    <Section term="Ready">
      <ReadySwitch
        ready={!isScheduleOff(task)}
        disabled={ready.isPending || planned.isPending}
        hints={SCHEDULE_HINTS}
        onChange={(on) => {
          (on ? ready : planned).mutate(task.key);
        }}
      />
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error.message}
        </p>
      )}
    </Section>
  );
}

/** The task's fact labels: editable on an open issue, else as they are (a scheduled task's Ready switch aside). */
export function TaskFields({ project, task }: { project: string; task: Detail }) {
  if (canEdit(task)) return <EditableFields project={project} task={task} />;
  return (
    <>
      {task.schedule && <ScheduleReady project={project} task={task} />}
      <Section term="Priority">
        <Priority task={task} />
      </Section>
      <Section term="Type">{shownType(task)}</Section>
      <Section term="Complexity">{task.complexity}</Section>
      <OtherLabels labels={task.labels} />
    </>
  );
}
