import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { projectQuery } from "@/api/queries";
import { tasksQuery } from "@/api/task-queries";
import { Empty, ErrorState, Loading } from "@/components/states";
import { TaskRow } from "@/components/tasks/task-row";
import { TrackerLink } from "@/components/tasks/task-bits";
import { Button } from "@/components/ui/button";
import { STATE_LABELS, TASK_STATES, TASK_TYPES, type TasksSearch } from "@/lib/tasks-search";

const COLUMNS = [
  "Key",
  "Title",
  "State",
  "Type",
  "Complexity",
  "Priority",
  "Last run",
  "Tracker",
  "Actions",
];
const fieldClass = "h-8 rounded-md border bg-card px-2 text-sm";

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs text-muted-foreground">
      {label}
      {children}
    </label>
  );
}

/** The text filter: applied on Enter or when the field loses focus, as each search reads the tracker. */
function TextField({
  value,
  onChange,
}: {
  value: string | undefined;
  onChange: (value: string | undefined) => void;
}) {
  const [draft, setDraft] = useState(value ?? "");
  const [shown, setShown] = useState(value);
  if (shown !== value) {
    setShown(value);
    setDraft(value ?? "");
  }
  const apply = () => {
    const next = draft.trim() || undefined;
    if (next !== value) onChange(next);
  };
  return (
    <Field label="Text">
      <input
        type="search"
        className={`${fieldClass} w-56`}
        placeholder="Key or title"
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value);
        }}
        onBlur={apply}
        onKeyDown={(event) => {
          if (event.key === "Enter") apply();
        }}
      />
    </Field>
  );
}

function TasksFilters({
  filters,
  onChange,
}: {
  filters: TasksSearch;
  onChange: (filters: TasksSearch) => void;
}) {
  const active = Object.values(filters).some((value) => value !== undefined);
  return (
    <form
      role="search"
      aria-label="Filter tasks"
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
      }}
    >
      <Field label="State">
        <select
          className={fieldClass}
          value={filters.state ?? ""}
          onChange={(event) => {
            onChange({ ...filters, state: TASK_STATES.find((s) => s === event.target.value) });
          }}
        >
          <option value="">Any</option>
          {TASK_STATES.map((state) => (
            <option key={state} value={state}>
              {STATE_LABELS[state]}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Type">
        <select
          className={fieldClass}
          value={filters.type ?? ""}
          onChange={(event) => {
            onChange({ ...filters, type: TASK_TYPES.find((t) => t === event.target.value) });
          }}
        >
          <option value="">Any</option>
          {TASK_TYPES.map((type) => (
            <option key={type} value={type}>
              {type}
            </option>
          ))}
        </select>
      </Field>
      <TextField
        value={filters.text}
        onChange={(text) => {
          onChange({ ...filters, text });
        }}
      />
      {active && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => {
            onChange({});
          }}
        >
          Clear filters
        </Button>
      )}
    </form>
  );
}

/** The project's issues on GitHub, where everything but these few actions happens. */
function useTrackerUrl(project: string): string | undefined {
  const detail = useQuery(projectQuery(project));
  const source = (
    detail.data?.settings as { task_source?: { kind?: string; repo?: string | null } } | undefined
  )?.task_source;
  return source?.kind === "github" && source.repo
    ? `https://github.com/${source.repo}/issues`
    : undefined;
}

/**
 * The Tasks page's body (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks): the project's open tasks as
 * its tracker has them, filtered, each with Run now and Mark ready. The caller keeps `search` (the URL).
 */
export function TasksList({
  project,
  search,
  onSearchChange,
}: {
  project: string;
  search: TasksSearch;
  onSearchChange: (search: TasksSearch) => void;
}) {
  const tasks = useQuery({ ...tasksQuery(project, search), placeholderData: keepPreviousData });
  const tracker = useTrackerUrl(project);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <TasksFilters filters={search} onChange={onSearchChange} />
        {tracker && <TrackerLink url={tracker} label="All issues in the tracker" />}
      </div>
      {tasks.isPending && <Loading label="Loading tasks…" />}
      {tasks.isError && (
        <ErrorState message="Could not load the tasks." onRetry={() => void tasks.refetch()} />
      )}
      {tasks.data?.length === 0 && <Empty title="No open tasks match" />}
      {tasks.data && tasks.data.length > 0 && (
        <div className="overflow-x-auto rounded-md border bg-card">
          <table aria-label="Tasks" className="w-full min-w-[60rem] text-left">
            <thead className="text-xs text-muted-foreground">
              <tr>
                {COLUMNS.map((column) => (
                  <th key={column} scope="col" className="px-3 py-2 font-medium">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {tasks.data.map((task) => (
                <TaskRow key={task.key} project={project} task={task} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
