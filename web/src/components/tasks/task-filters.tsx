import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { trackerQuery } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import {
  COMPLEXITIES,
  PRIORITIES,
  STATE_LABELS,
  TASK_STATES,
  TASK_TYPES,
  type TasksSearch,
} from "@/lib/tasks-search";
import { useSettled } from "@/lib/use-settled";

// The Tasks page's search and filters over fact's own fields and labels, applied in the page as the list is fact's
// copy; a notice under them sends a full search to the task tracker.

const fieldClass = "h-8 rounded-md border bg-card px-2 text-sm";

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs text-muted-foreground">
      {label}
      {children}
    </label>
  );
}

function Choice<T extends string>({
  label,
  value,
  options,
  names,
  onChange,
}: {
  label: string;
  value: T | undefined;
  options: readonly T[];
  names?: Partial<Record<T, string>>;
  onChange: (value: T | undefined) => void;
}) {
  return (
    <Field label={label}>
      <select
        className={fieldClass}
        value={value ?? ""}
        onChange={(event) => {
          onChange(options.find((option) => option === event.target.value));
        }}
      >
        <option value="">Any</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {names?.[option] ?? option}
          </option>
        ))}
      </select>
    </Field>
  );
}

export function TasksFilters({
  filters,
  onChange,
}: {
  filters: TasksSearch;
  onChange: (filters: TasksSearch) => void;
}) {
  const set = <K extends keyof TasksSearch>(key: K) => {
    return (value: TasksSearch[K]) => {
      onChange({ ...filters, [key]: value });
    };
  };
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
      <Field label="Search">
        <input
          type="search"
          className={`${fieldClass} w-64`}
          placeholder="Key or title"
          value={filters.text ?? ""}
          onChange={(event) => {
            set("text")(event.target.value || undefined);
          }}
        />
      </Field>
      <Choice
        label="State"
        value={filters.state}
        options={TASK_STATES}
        names={STATE_LABELS}
        onChange={set("state")}
      />
      <Choice label="Type" value={filters.type} options={TASK_TYPES} onChange={set("type")} />
      <Choice
        label="Complexity"
        value={filters.complexity}
        options={COMPLEXITIES}
        onChange={set("complexity")}
      />
      <Choice
        label="Priority"
        value={filters.priority}
        options={PRIORITIES}
        onChange={set("priority")}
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

/** What the search covers, and the same search in the task tracker for everything else. */
export function SearchNotice({ project, search }: { project: string; search: TasksSearch }) {
  const settled = useSettled(JSON.stringify(search));
  const tracker = useQuery(trackerQuery(project, JSON.parse(settled) as TasksSearch));
  const url = tracker.data?.search_url;
  return (
    <p
      role="note"
      className="flex w-fit max-w-full flex-wrap items-center gap-x-2 gap-y-1 rounded-md border border-dashed bg-paper-raised px-3 py-1.5 text-xs text-muted-foreground"
    >
      <span>Searching fact&apos;s copy of ready and planned tasks.</span>
      {url && (
        <a
          href={url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 text-sage-ink hover:underline"
        >
          For a full search, open this search in the task tracker
          <Icon name="external" className="size-3.5" />
        </a>
      )}
    </p>
  );
}
