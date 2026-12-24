import { useQuery } from "@tanstack/react-query";
import { trackerQuery } from "@/api/task-queries";
import { FilterChips, FiltersSheet, FilterSelect } from "@/components/filters";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { FilterChip } from "@/components/ui/filter-chip";
import { Field, Input } from "@/components/ui/input";
import { tasksFiltersOn } from "@/lib/filters-on";
import { useNarrow } from "@/lib/narrow";
import {
  COMPLEXITIES,
  hasFilters,
  PRIORITIES,
  SORT_LABELS,
  TASK_SORTS,
  TASK_TYPES,
  showsClosed,
  withState,
  type TasksSearch,
} from "@/lib/tasks-search";
import { CLOSED_STATUSES, FILTER_STATUSES, STATUS_LABELS } from "@/lib/task-states";
import { useSettled } from "@/lib/use-settled";

// All tasks' toolbar, as the Runs page's filters: a search, the Open / Closed toggle and filter fields over fact's own
// fields and labels, applied by the API to fact's copy of the tasks; a notice under it sends the same search to the
// task tracker for everything else. Status is a select like the others, one option per task state
// (`@/lib/task-status`), All first; Done and Closed list the closed tasks. The Finished view has the same toolbar
// without the toggle, the Status filter and the order (its tasks are closed, newest closed first). On a narrow window the filters and the order open in a sheet (`FiltersSheet`), over the same URL.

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

interface ToolbarProps {
  search: TasksSearch;
  counts: { open: number; closed: number } | undefined;
  /** The Label filter's choices (`taskLabelsQuery`). */
  labels: readonly string[];
  onChange: (search: TasksSearch) => void;
  /** The Finished view's: no Open / Closed toggle, state or order. */
  finished?: boolean;
}

function SearchInput({
  search,
  onChange,
  className,
}: Pick<ToolbarProps, "search" | "onChange"> & { className?: string }) {
  return (
    <Input
      type="search"
      size="sm"
      icon={<Icon name="search" />}
      className={className ?? "w-56"}
      placeholder="Key or title"
      value={search.text ?? ""}
      onChange={(event) => {
        onChange({ ...search, text: event.target.value || undefined });
      }}
    />
  );
}

/** Every filter but the search text, then the order: in the toolbar's row, or in the sheet of a narrow window. */
function FilterFields({ search, counts, labels, onChange, finished = false }: ToolbarProps) {
  const set = <K extends keyof TasksSearch>(key: K) => {
    return (value: TasksSearch[K]) => {
      onChange({ ...search, [key]: value });
    };
  };
  return (
    <>
      {!finished && <OpenClosed search={search} counts={counts} onChange={onChange} />}
      {!finished && (
        <FilterSelect
          label="Status"
          any="All"
          value={search.state}
          options={FILTER_STATUSES}
          names={STATUS_LABELS}
          onChange={(state) => {
            onChange(withState(search, state));
          }}
        />
      )}
      <FilterSelect
        label="Label"
        value={search.label}
        options={
          search.label && !labels.includes(search.label) ? [...labels, search.label] : labels
        }
        onChange={set("label")}
      />
      <FilterSelect label="Type" value={search.type} options={TASK_TYPES} onChange={set("type")} />
      <FilterSelect
        label="Complexity"
        value={search.complexity}
        options={COMPLEXITIES}
        onChange={set("complexity")}
      />
      <FilterSelect
        label="Priority"
        value={search.priority}
        options={PRIORITIES}
        onChange={set("priority")}
      />
      {!finished && (
        <FilterSelect
          label="Order"
          any={SORT_LABELS.priority}
          value={search.sort}
          options={TASK_SORTS}
          names={SORT_LABELS}
          onChange={set("sort")}
        />
      )}
    </>
  );
}

/** On a narrow window: the Filters button beside the view's, the search under them, then the filters that are on. */
function NarrowToolbar(props: ToolbarProps) {
  const { search, onChange, finished = false } = props;
  const on = tasksFiltersOn(search, finished);
  const order = finished || !search.sort ? undefined : `Order: ${SORT_LABELS[search.sort]}`;
  return (
    <div className="flex flex-col gap-3">
      <FiltersSheet
        count={on.length}
        onClear={() => {
          onChange({ view: search.view, sort: search.sort, text: search.text });
        }}
      >
        <FilterFields {...props} />
      </FiltersSheet>
      <Field label="Search" hideLabel>
        <SearchInput search={search} onChange={onChange} className="w-full" />
      </Field>
      <FilterChips filters={on} order={order} onChange={onChange} />
    </div>
  );
}

/** The toolbar over the table. */
export function TasksToolbar(props: ToolbarProps) {
  const { search, onChange } = props;
  if (useNarrow()) return <NarrowToolbar {...props} />;
  return (
    <div className="flex flex-col gap-3">
      <form
        role="search"
        aria-label="Filter tasks"
        className="flex flex-wrap items-end gap-3"
        onSubmit={(event) => {
          event.preventDefault();
        }}
      >
        <Field label="Search">
          <SearchInput search={search} onChange={onChange} />
        </Field>
        <FilterFields {...props} />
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
  const narrow = useNarrow();
  if (narrow && !search.text) return null; // on a narrow window the list comes first: only a search is worth the line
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
