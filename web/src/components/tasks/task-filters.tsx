import { useQuery } from "@tanstack/react-query";

import { trackerQuery } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import {
  COMPLEXITIES,
  hasFilters,
  PRIORITIES,
  SORT_LABELS,
  STATE_LABELS,
  TASK_SORTS,
  TASK_STATES,
  TASK_TYPES,
  type TasksSearch,
} from "@/lib/tasks-search";
import { useSettled } from "@/lib/use-settled";
import { cn } from "@/lib/utils";

// All tasks' search and filters over fact's own fields and labels, applied in the page as the list is fact's copy;
// a notice under the search sends the same search to the task tracker for everything else.

/** A compact filter dropdown, as GitHub's issue list has them: its name while it filters nothing. */
function Choice<T extends string>({
  label,
  value,
  options,
  names,
  any = label,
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
    <select
      aria-label={label}
      value={value ?? ""}
      onChange={(event) => {
        onChange(options.find((option) => option === event.target.value));
      }}
      className={cn(
        "field-sizing-content h-7 max-w-48 rounded-md border-0 bg-transparent pr-1 pl-2 text-sm hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
        value ? "font-medium text-ink" : "text-ink-muted",
      )}
    >
      <option value="">{any}</option>
      {options.map((option) => (
        <option key={option} value={option}>
          {names?.[option] ?? option}
        </option>
      ))}
    </select>
  );
}

/** The search box over the list. */
export function TasksSearchBox({
  search,
  onChange,
}: {
  search: TasksSearch;
  onChange: (search: TasksSearch) => void;
}) {
  return (
    <form
      role="search"
      aria-label="Search tasks"
      className="flex items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault();
      }}
    >
      <label className="relative flex min-w-0 flex-1 items-center">
        <span className="sr-only">Search</span>
        <Icon name="search" className="pointer-events-none absolute left-2.5 text-ink-muted" />
        <input
          type="search"
          className="h-9 w-full rounded-md border bg-card pr-3 pl-8 text-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          placeholder="Search by key or title"
          value={search.text ?? ""}
          onChange={(event) => {
            onChange({ ...search, text: event.target.value || undefined });
          }}
        />
      </label>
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

/** The filter dropdowns at the right of the list's header; `labels` are the fact labels the tasks carry. */
export function TasksFilterMenus({
  search,
  labels,
  onChange,
}: {
  search: TasksSearch;
  labels: readonly string[];
  onChange: (search: TasksSearch) => void;
}) {
  const set = <K extends keyof TasksSearch>(key: K) => {
    return (value: TasksSearch[K]) => {
      onChange({ ...search, [key]: value });
    };
  };
  return (
    <div role="group" aria-label="Filter tasks" className="flex flex-wrap items-center gap-1">
      {!search.closed && (
        <Choice
          label="State"
          value={search.state}
          options={TASK_STATES}
          names={STATE_LABELS}
          onChange={set("state")}
        />
      )}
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
      <Choice
        label="Sort"
        any={`Sort: ${SORT_LABELS.priority}`}
        value={search.sort}
        options={TASK_SORTS}
        names={{
          newest: `Sort: ${SORT_LABELS.newest}`,
          oldest: `Sort: ${SORT_LABELS.oldest}`,
          title: `Sort: ${SORT_LABELS.title}`,
        }}
        onChange={set("sort")}
      />
    </div>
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
      className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-md border border-dashed bg-paper-raised px-3 py-1.5 text-xs text-muted-foreground"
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
