import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { Select } from "@/components/ui/select";
import { trackerQuery } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import {
  COMPLEXITIES,
  hasFilters,
  KIND_LABELS,
  PRIORITIES,
  SORT_LABELS,
  STATE_LABELS,
  TASK_SORTS,
  TASK_KINDS,
  TASK_STATES,
  TASK_TYPES,
  type TasksSearch,
} from "@/lib/tasks-search";
import { useSettled } from "@/lib/use-settled";
import { cn } from "@/lib/utils";

// All tasks' toolbar, as the Runs page's filters: a search, the Open / Closed toggle and filter fields over fact's own
// fields and labels, applied in the page as the list is fact's copy; a notice under it sends the same search to the
// task tracker for everything else. The Finished view has the same toolbar without the toggle, the state and the order
// (its tasks are closed, newest closed first), its filters applied by the API.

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
  any = "Any",
  onChange,
}: {
  label: string;
  value: T | undefined;
  options: readonly T[];
  names?: Partial<Record<T, string>>;
  /** The first option: what filters nothing. */
  any?: string;
  onChange: (value: T | undefined) => void;
}) {
  return (
    <Field label={label}>
      <Select
        value={value ?? ""}
        onChange={(event) => {
          onChange(options.find((option) => option === event.target.value));
        }}
      >
        <option value="">{any}</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {names?.[option] ?? option}
          </option>
        ))}
      </Select>
    </Field>
  );
}

/** Open or closed tasks, each with its count. */
function OpenClosed({
  search,
  counts,
  onChange,
}: {
  search: TasksSearch;
  counts: { open: number; closed: number } | undefined;
  onChange: (search: TasksSearch) => void;
}) {
  const option = (label: string, count: number | undefined, closed: boolean) => (
    <button
      type="button"
      aria-pressed={Boolean(search.closed) === closed}
      onClick={() => {
        onChange(
          closed ? { ...search, closed: true, state: undefined } : { ...search, closed: undefined },
        );
      }}
      className={cn(
        "px-2.5 text-sm first:rounded-l-md last:rounded-r-md",
        Boolean(search.closed) === closed
          ? "bg-paper-sunken font-medium text-ink"
          : "text-ink-muted hover:text-ink",
      )}
    >
      {count ?? "–"} {label}
    </button>
  );
  return (
    <div className="flex flex-col gap-1 text-xs text-muted-foreground">
      <span>Show</span>
      <div role="group" aria-label="Open or closed" className="flex h-8 rounded-md border bg-card">
        {option("Open", counts?.open, false)}
        {option("Closed", counts?.closed, true)}
      </div>
    </div>
  );
}

/** The toolbar over the table; `labels` are the labels the tasks carry, for the Label filter. */
export function TasksToolbar({
  search,
  counts,
  labels,
  onChange,
  finished = false,
}: {
  search: TasksSearch;
  counts: { open: number; closed: number } | undefined;
  labels: readonly string[];
  onChange: (search: TasksSearch) => void;
  /** The Finished view's: no Open / Closed toggle, state or order. */
  finished?: boolean;
}) {
  const set = <K extends keyof TasksSearch>(key: K) => {
    return (value: TasksSearch[K]) => {
      onChange({ ...search, [key]: value });
    };
  };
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
          className={cn(fieldClass, "w-56")}
          placeholder="Key or title"
          value={search.text ?? ""}
          onChange={(event) => {
            onChange({ ...search, text: event.target.value || undefined });
          }}
        />
      </Field>
      {!finished && <OpenClosed search={search} counts={counts} onChange={onChange} />}
      {!search.closed && !finished && (
        <Choice
          label="State"
          value={search.state}
          options={TASK_STATES}
          names={STATE_LABELS}
          onChange={set("state")}
        />
      )}
      <Choice
        label="Kind"
        any="All"
        value={search.kind}
        options={TASK_KINDS}
        names={KIND_LABELS}
        onChange={set("kind")}
      />
      <Choice label="Label" value={search.label} options={labels} onChange={set("label")} />
      <Choice label="Type" value={search.type} options={TASK_TYPES} onChange={set("type")} />
      <Choice
        label="Complexity"
        value={search.complexity}
        options={COMPLEXITIES}
        onChange={set("complexity")}
      />
      <Choice
        label="Priority"
        value={search.priority}
        options={PRIORITIES}
        onChange={set("priority")}
      />
      {!finished && (
        <Choice
          label="Order"
          any={SORT_LABELS.priority}
          value={search.sort}
          options={TASK_SORTS}
          names={SORT_LABELS}
          onChange={set("sort")}
        />
      )}
      {hasFilters(search) && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => {
            onChange({ view: search.view, closed: search.closed, sort: search.sort });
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
      className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground"
    >
      <span>Searching fact&apos;s copy of the tasks it knows (those with a fact label).</span>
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
