import { useContext, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { FilterChip } from "@/components/ui/filter-chip";
import { Field } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Sheet, SheetTitle } from "@/components/ui/sheet";
import type { FilterOn } from "@/lib/filters-on";
import { NarrowToolbarContext } from "@/lib/narrow";

// What the filters of a list share (docs/design/components.md, Filters): a filter's select, and on a narrow window the
// one Filters button with how many are on, which opens them and the order in a sheet, and the chips of those that are
// on above the list. A filter applies as it is picked: the sheet's main button only shows the results, by closing it.

/** A filter, or the list's order: a labelled select whose first option, `any`, filters nothing. */
export function FilterSelect<T extends string>({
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

/** The Filters button, beside the page's view or title (`NarrowToolbarContext`), and its sheet holding `children`. */
export function FiltersSheet({
  count,
  onClear,
  children,
}: {
  /** How many of its filters are on. */
  count: number;
  onClear: () => void;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const slot = useContext(NarrowToolbarContext);
  const close = () => {
    setOpen(false);
  };
  const button = (
    <Button
      variant="secondary"
      aria-haspopup="dialog"
      aria-expanded={open}
      className="h-11"
      onClick={() => {
        setOpen(true);
      }}
    >
      <Icon name="filters" />
      Filters
      {count > 0 && " "}
      {count > 0 && <span className="font-mono text-xs font-bold">{count}</span>}
    </Button>
  );
  return (
    <>
      {slot === undefined ? button : slot && createPortal(button, slot)}
      <Sheet open={open} onClose={close} label="Filters">
        <SheetTitle>Filters</SheetTitle>
        <div className="flex flex-col gap-3 px-3 pb-1">
          {children}
          {count > 0 && (
            <Button variant="link" size="sm" className="self-start px-0" onClick={onClear}>
              Clear filters
            </Button>
          )}
          <Button className="h-11" onClick={close}>
            <Icon name="filters" />
            Show results
          </Button>
        </div>
      </Sheet>
    </>
  );
}

/** The filters that are on, each a chip that removes it, and the list's order when it is not the usual one. */
export function FilterChips<S>({
  filters,
  order,
  onChange,
}: {
  filters: readonly FilterOn<S>[];
  order?: string | undefined;
  onChange: (search: S) => void;
}) {
  if (filters.length === 0 && order === undefined) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      {filters.length > 0 && (
        <div role="group" aria-label="Filters on" className="flex min-w-0 flex-wrap gap-2">
          {filters.map((filter) => (
            <FilterChip
              key={filter.label}
              pressed
              aria-label={`Remove ${filter.label}: ${filter.value}`}
              className="max-w-full"
              onClick={() => {
                onChange(filter.without);
              }}
            >
              <span className="truncate">
                {filter.label}: {filter.value}
              </span>
              <Icon name="close" />
            </FilterChip>
          ))}
        </div>
      )}
      {order !== undefined && <span className="ml-auto text-muted-foreground">{order}</span>}
    </div>
  );
}
