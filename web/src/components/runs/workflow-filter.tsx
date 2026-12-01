import { useEffect, useId, useRef, useState } from "react";

// The Runs page's workflow filter: a dropdown of checkboxes, one per workflow the project (or, across projects, any
// project) declares, plus any selected one no project declares now, so it can be unchecked.

function useDismiss(open: boolean, close: () => void) {
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) close();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, close]);
  return root;
}

function summary(selected: readonly string[]): string {
  if (selected.length === 0) return "Any";
  if (selected.length === 1) return selected[0] ?? "";
  return `${String(selected.length)} workflows`;
}

export function WorkflowFilter({
  options,
  value,
  fieldClass,
  onChange,
}: {
  options: readonly string[];
  value: readonly string[] | undefined;
  fieldClass: string;
  onChange: (value: string[] | undefined) => void;
}) {
  const [open, setOpen] = useState(false);
  const labelId = useId();
  const root = useDismiss(open, () => {
    setOpen(false);
  });
  const selected = value ?? [];
  const shown = [...new Set([...options, ...selected])].sort();
  const toggle = (name: string) => {
    const next = selected.includes(name)
      ? selected.filter((known) => known !== name)
      : [...selected, name];
    onChange(next.length > 0 ? next.sort() : undefined);
  };
  return (
    <div ref={root} className="relative flex flex-col gap-1 text-xs text-muted-foreground">
      <span id={labelId}>Workflow</span>
      <button
        type="button"
        aria-labelledby={labelId}
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
        }}
        className={`${fieldClass} flex w-36 items-center justify-between gap-1 text-left text-foreground`}
      >
        <span className="truncate">{summary(selected)}</span>
        <svg
          aria-hidden="true"
          viewBox="0 0 16 16"
          className="size-3.5 shrink-0"
          fill="currentColor"
        >
          <path d="M4 6l4 4 4-4z" />
        </svg>
      </button>
      {open && (
        <fieldset className="shadow-md absolute top-full left-0 z-20 mt-1 flex max-h-72 w-56 max-w-[calc(100vw-2rem)] flex-col overflow-y-auto rounded-md border bg-popover p-1 text-sm text-foreground">
          <legend className="sr-only">Workflows shown</legend>
          {shown.length === 0 && <p className="px-2 py-1.5 text-muted-foreground">No workflows</p>}
          {shown.map((name) => (
            <label
              key={name}
              className="flex cursor-pointer items-center gap-2 rounded-sm px-2 py-1.5 hover:bg-accent"
            >
              <input
                type="checkbox"
                checked={selected.includes(name)}
                onChange={() => {
                  toggle(name);
                }}
              />
              <span className="truncate">{name}</span>
            </label>
          ))}
        </fieldset>
      )}
    </div>
  );
}
