import { WorkflowFilter } from "@/components/runs/workflow-filter";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { RUN_OUTCOMES, RUN_STATUSES, STARTED_BY, type RunsSearch } from "@/lib/runs-search";

type Filters = Omit<RunsSearch, "page">;

/** The filters this form sets; the others come from an Insights link (`FromInsights`). */
const FORM_KEYS = ["status", "outcome", "started_by", "workflow", "from", "to"] as const;

function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T | undefined;
  options: readonly T[];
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
        <option value="">Any</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {option.replace(/_/g, " ")}
          </option>
        ))}
      </Select>
    </Field>
  );
}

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

/**
 * The Runs page's filters; each change replaces the filters (the page goes back to the first). Clear filters clears
 * this form's, keeping what an Insights link set.
 */
export function RunsFilters({
  filters,
  workflows,
  onChange,
}: {
  filters: Filters;
  /** The workflow names to choose from. */
  workflows: readonly string[];
  onChange: (filters: Filters) => void;
}) {
  const set = <K extends keyof Filters>(key: K) => {
    return (value: Filters[K]) => {
      onChange({ ...filters, [key]: value });
    };
  };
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
      <Choice
        label="Status"
        value={filters.status}
        options={RUN_STATUSES}
        onChange={set("status")}
      />
      <Choice
        label="Outcome"
        value={filters.outcome}
        options={RUN_OUTCOMES}
        onChange={set("outcome")}
      />
      <Choice
        label="Started by"
        value={filters.started_by}
        options={STARTED_BY}
        onChange={set("started_by")}
      />
      <WorkflowFilter options={workflows} value={filters.workflow} onChange={set("workflow")} />
      <DayField label="From" value={filters.from} onChange={set("from")} />
      <DayField label="To" value={filters.to} onChange={set("to")} />
      {active && (
        <Button
          type="button"
          variant="link"
          size="sm"
          onClick={() => {
            onChange(
              Object.fromEntries(
                Object.entries(filters).filter(
                  ([key]) => !(FORM_KEYS as readonly string[]).includes(key),
                ),
              ),
            );
          }}
        >
          Clear filters
        </Button>
      )}
    </form>
  );
}
