import { FilterChips, FiltersSheet, FilterSelect } from "@/components/filters";
import { WorkflowChoices, WorkflowFilter } from "@/components/runs/workflow-filter";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { runsFiltersOn } from "@/lib/filters-on";
import {
  RUN_OUTCOMES,
  RUN_SORTS,
  RUN_STATUSES,
  STARTED_BY,
  type RunsSearch,
} from "@/lib/runs-search";

type Filters = Omit<RunsSearch, "page">;

/** The filters this form sets; the others come from an Insights link (`FromInsights`). */
const FORM_KEYS = ["status", "outcome", "started_by", "workflow", "from", "to"] as const;

function DayField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string | undefined;
  onChange: (value: string | undefined) => void;
}) {
  return (
    <Field label={label}>
      <Input
        type="date"
        size="sm"
        value={value ?? ""}
        onChange={(event) => {
          onChange(event.target.value || undefined);
        }}
      />
    </Field>
  );
}

/** An option's words: "nothing to do". */
const words = <T extends string>(options: readonly T[]) =>
  Object.fromEntries(options.map((option) => [option, option.replace(/_/g, " ")])) as Record<
    T,
    string
  >;
const STATUS_WORDS = words(RUN_STATUSES);
const OUTCOME_WORDS = words(RUN_OUTCOMES);

const ORDERS = { cost: "Highest cost", duration: "Longest" } as const;
const USUAL_ORDER = "In progress first";

interface RunsFiltersProps {
  filters: Filters;
  /** The workflow names to choose from. */
  workflows: readonly string[];
  onChange: (filters: Filters) => void;
}

/** Without the form's own filters: what an Insights link set stays, and so does the order. */
function cleared(filters: Filters): Filters {
  return Object.fromEntries(
    Object.entries(filters).filter(([key]) => !(FORM_KEYS as readonly string[]).includes(key)),
  );
}

function FilterFields({
  filters,
  workflows,
  onChange,
  sheet = false,
}: RunsFiltersProps & {
  /** In the sheet of a narrow window: the workflows are listed in it, where a menu has no room to open. */
  sheet?: boolean;
}) {
  const set = <K extends keyof Filters>(key: K) => {
    return (value: Filters[K]) => {
      onChange({ ...filters, [key]: value });
    };
  };
  const Workflows = sheet ? WorkflowChoices : WorkflowFilter;
  return (
    <>
      <FilterSelect
        label="Status"
        value={filters.status}
        options={RUN_STATUSES}
        names={STATUS_WORDS}
        onChange={set("status")}
      />
      <FilterSelect
        label="Outcome"
        value={filters.outcome}
        options={RUN_OUTCOMES}
        names={OUTCOME_WORDS}
        onChange={set("outcome")}
      />
      <FilterSelect
        label="Started by"
        value={filters.started_by}
        options={STARTED_BY}
        onChange={set("started_by")}
      />
      <Workflows options={workflows} value={filters.workflow} onChange={set("workflow")} />
      <DayField label="From" value={filters.from} onChange={set("from")} />
      <DayField label="To" value={filters.to} onChange={set("to")} />
    </>
  );
}

/**
 * On a narrow window: the Filters button beside the page's title, the filters and the order in its sheet, and those
 * that are on as chips. With `fromInsights` the From Insights row names the workflow and the order, so these do not.
 */
export function NarrowRunsFilters({
  fromInsights,
  ...props
}: RunsFiltersProps & { fromInsights: boolean }) {
  const { filters, onChange } = props;
  const on = runsFiltersOn(filters);
  const chips = fromInsights ? on.filter((filter) => filter.label !== "Workflow") : on;
  const order = filters.sort && !fromInsights ? `Order: ${ORDERS[filters.sort]}` : undefined;
  return (
    <>
      <FiltersSheet
        count={on.length}
        onClear={() => {
          onChange(cleared(filters));
        }}
      >
        <FilterFields {...props} sheet />
        <FilterSelect
          label="Order"
          any={USUAL_ORDER}
          value={filters.sort}
          options={RUN_SORTS}
          names={ORDERS}
          onChange={(sort) => {
            onChange({ ...filters, sort });
          }}
        />
      </FiltersSheet>
      <FilterChips filters={chips} order={order} onChange={onChange} />
    </>
  );
}

/**
 * The Runs page's filters; each change replaces the filters (the page goes back to the first). Clear filters clears
 * this form's, keeping what an Insights link set.
 */
export function RunsFilters(props: RunsFiltersProps) {
  const { filters, onChange } = props;
  const active = FORM_KEYS.some((key) => filters[key] !== undefined);
  return (
    <form
      role="search"
      aria-label="Filter runs"
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
      }}
    >
      <FilterFields {...props} />
      {active && (
        <Button
          type="button"
          variant="link"
          size="sm"
          onClick={() => {
            onChange(cleared(filters));
          }}
        >
          Clear filters
        </Button>
      )}
    </form>
  );
}
