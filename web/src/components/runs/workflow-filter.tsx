import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { fieldVariants } from "@/components/ui/field";
import { MENU_ROW, MenuFooter } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

// The Runs page's workflow filter: a multi-select (a field-looking trigger opening checkbox rows, Clear and a count),
// one row per workflow the project (or, across projects, any project) declares, plus any selected one no project
// declares now, so it can be unchecked.

function summary(selected: readonly string[]): string {
  if (selected.length === 0) return "Any";
  if (selected.length === 1) return selected[0] ?? "";
  return `${String(selected.length)} workflows`;
}

interface WorkflowProps {
  options: readonly string[];
  value: readonly string[] | undefined;
  onChange: (value: string[] | undefined) => void;
}

/** The project's workflows, plus any selected one it no longer declares. */
function shownNames({ options, value }: WorkflowProps): string[] {
  return [...new Set([...options, ...(value ?? [])])].sort();
}

/** A checkbox per workflow. */
function Choices(props: WorkflowProps) {
  const { value: selected = [], onChange } = props;
  const toggle = (name: string) => {
    const next = selected.includes(name)
      ? selected.filter((known) => known !== name)
      : [...selected, name];
    onChange(next.length > 0 ? next.sort() : undefined);
  };
  const shown = shownNames(props);
  return (
    <>
      {shown.length === 0 && <p className="px-2 py-1.5 text-muted-foreground">No workflows</p>}
      {shown.map((name) => (
        <Checkbox
          key={name}
          className={MENU_ROW}
          checked={selected.includes(name)}
          onChange={() => {
            toggle(name);
          }}
        >
          <span className="truncate">{name}</span>
        </Checkbox>
      ))}
    </>
  );
}

/** The same choices listed in place, in the filters' sheet of a narrow window. */
export function WorkflowChoices(props: WorkflowProps) {
  return (
    <fieldset className="flex flex-col text-sm">
      <legend className="pb-1 text-xs font-medium text-muted-foreground">Workflow</legend>
      <Choices {...props} />
    </fieldset>
  );
}

export function WorkflowFilter(props: WorkflowProps) {
  const [open, setOpen] = useState(false);
  const labelId = useId();
  const { value: selected = [], onChange } = props;
  const shown = shownNames(props);
  return (
    <div className="flex flex-col gap-1">
      <span id={labelId} className="text-xs font-medium text-muted-foreground">
        Workflow
      </span>
      <Popover
        open={open}
        onClose={() => {
          setOpen(false);
        }}
        className="flex w-56 flex-col p-1"
        trigger={
          <button
            type="button"
            aria-labelledby={labelId}
            aria-haspopup="true"
            aria-expanded={open}
            onClick={() => {
              setOpen(!open);
            }}
            className={cn(
              fieldVariants({ size: "sm" }),
              "flex w-36 items-center justify-between gap-1 text-left",
            )}
          >
            <span className="truncate">{summary(selected)}</span>
            <svg
              aria-hidden="true"
              viewBox="0 0 16 16"
              className="size-3.5 shrink-0 text-ink-muted"
              fill="currentColor"
            >
              <path d="M4 6l4 4 4-4z" />
            </svg>
          </button>
        }
      >
        <fieldset className="flex max-h-72 flex-col gap-0.5 overflow-y-auto">
          <legend className="sr-only">Workflows shown</legend>
          <Choices {...props} />
        </fieldset>
        <MenuFooter className="flex items-center justify-between gap-2">
          <Button
            type="button"
            variant="link"
            size="sm"
            className="h-auto px-0"
            disabled={selected.length === 0}
            onClick={() => {
              onChange(undefined);
            }}
          >
            Clear
          </Button>
          <span className="font-mono text-xs text-ink-muted">
            {selected.length} of {shown.length}
          </span>
        </MenuFooter>
      </Popover>
    </div>
  );
}
