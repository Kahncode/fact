import { useQuery } from "@tanstack/react-query";
import { trackerQuery } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { FilterChip } from "@/components/ui/filter-chip";
import { Field, Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  COMPLEXITIES,
  hasFilters,
  PLANNING_PHASE_LABELS,
  PRIORITIES,
  SORT_LABELS,
  TASK_SORTS,
  PLANNING_PHASES,
  TASK_TYPES,
  showsClosed,
  withState,
  type TasksSearch,
} from "@/lib/tasks-search";
import { CLOSED_STATUSES, STATUS_LABELS, TASK_STATUSES } from "@/lib/task-status";
import { useSettled } from "@/lib/use-settled";

// All tasks' toolbar, as the Runs page's filters: a search, the Open / Closed toggle and filter fields over fact's own
// fields and labels, applied in the page as the list is fact's copy; a notice under it sends the same search to the
// task tracker for everything else. Above them, the Status filter: one chip per task state (`@/lib/task-status`), All
// first; Done and Closed list the closed tasks. The Finished view has the same toolbar without the toggle, the Status
// filter and the order (its tasks are closed, newest closed first), its filters applied by the API.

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
    <FilterChip
      pressed={showsClosed(search) === closed}
      onClick={() => {
        // a state of the other side no longer applies
        const state =
          search.state && CLOSED_STATUSES.includes(search.state) === closed
            ? search.state
            : undefined;
        onChange({ ...search, closed: closed ? true : undefined, state });
      }}
    >
      {count ?? "–"} {label}
    </FilterChip>
  );
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs font-medium text-muted-foreground">Show</span>
      <div role="group" aria-label="Open or closed" className="flex gap-1">
        {option("Open", counts?.open, false)}
        {option("Closed", counts?.closed, true)}
      </div>
    </div>
  );
}

/** The Status filter: All, then one chip per task state. */
export function StatusFilter({
  search,
  onChange,
}: {
  search: TasksSearch;
  onChange: (search: TasksSearch) => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span id="status-filter" className="text-xs font-medium text-muted-foreground">
        Status
      </span>
      <div role="group" aria-labelledby="status-filter" className="flex flex-wrap gap-1">
        <FilterChip
          pressed={search.state === undefined}
          onClick={() => {
            onChange(withState(search, undefined));
          }}
        >
          All
        </FilterChip>
        {TASK_STATUSES.map((state) => (
          <FilterChip
            key={state}
            pressed={search.state === state}
            onClick={() => {
              onChange(withState(search, state));
            }}
          >
            {STATUS_LABELS[state]}
          </FilterChip>
        ))}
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
    <div className="flex flex-col gap-3">
      {!finished && <StatusFilter search={search} onChange={onChange} />}
      <form
        role="search"
        aria-label="Filter tasks"
        className="flex flex-wrap items-end gap-3"
        onSubmit={(event) => {
          event.preventDefault();
        }}
      >
        <Field label="Search">
          <Input
            type="search"
            size="sm"
            icon={<Icon name="search" />}
            className="w-56"
            placeholder="Key or title"
            value={search.text ?? ""}
            onChange={(event) => {
              onChange({ ...search, text: event.target.value || undefined });
            }}
          />
        </Field>
        {!finished && <OpenClosed search={search} counts={counts} onChange={onChange} />}
        <Choice
          label="Planning phase"
          any="All"
          value={search.planning_phase}
          options={PLANNING_PHASES}
          names={PLANNING_PHASE_LABELS}
          onChange={set("planning_phase")}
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
            variant="link"
            size="sm"
            onClick={() => {
              onChange({ view: search.view, closed: search.closed, sort: search.sort });
            }}
          >
            Clear filters
          </Button>
        )}
      </form>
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
