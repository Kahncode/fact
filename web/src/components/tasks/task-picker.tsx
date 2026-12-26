import { useQuery } from "@tanstack/react-query";
import { useId, useState, type KeyboardEvent } from "react";

import type { Schemas } from "@/api/client";
import { taskSearchQuery } from "@/api/search-queries";
import { Field, FieldHelp, Input } from "@/components/ui/input";
import { MENU_ROW } from "@/components/ui/menu";
import { StatusDot } from "@/components/ui/status-dot";
import { POPOVER_SURFACE } from "@/components/ui/surface";
import { isInternalKey, shortKey, taskRepo } from "@/lib/task-key";
import { API_STATE_STATUS, STATUS_LABELS, STATUS_TONES } from "@/lib/task-states";
import { useSettled } from "@/lib/use-settled";
import { cn } from "@/lib/utils";

// A field that takes one task of the project (docs/design/components-product.md, TaskPicker): a number, words of a
// title or a whole key, with the tasks they find listed under it as the header's search lists them. Picking one fills
// its key. A whole key typed or pasted stands as it is, found or not. The project's issues alone are suggested:
// fact's own internal tasks are not what a person picks here.

type Found = Schemas["SearchTask"];

const SHOWN = 8;

function useSuggestions(project: string, text: string, openOnly: boolean, benchmarkable: boolean) {
  const settled = useSettled(text);
  const query = useQuery(taskSearchQuery(project, settled, benchmarkable));
  // Only the results for the text as it is now: Enter must never pick from an earlier text's results.
  const current = settled === text ? query.data : undefined;
  const tasks = (current ?? [])
    .filter((task) => !isInternalKey(task.key) && !(openOnly && task.state === "closed"))
    .slice(0, SHOWN);
  return { tasks, failed: settled === text && query.isError, searching: current === undefined };
}

function Option({ task, withRepo }: { task: Found; withRepo: boolean }) {
  const status = API_STATE_STATUS[task.state];
  return (
    <>
      <span className="shrink-0 font-mono">{shortKey(task.key)}</span>
      <span className="min-w-0 flex-1 truncate">{task.title}</span>
      {withRepo && (
        <span className="shrink-0 text-xs text-muted-foreground max-sm:hidden">
          {taskRepo(task.key)}
        </span>
      )}
      <span className="flex shrink-0 items-center gap-1.5 text-xs text-muted-foreground">
        <StatusDot status={STATUS_TONES[status]} />
        {STATUS_LABELS[status]}
      </span>
    </>
  );
}

export function TaskPicker({
  project,
  label,
  help,
  value,
  max,
  openOnly = false,
  benchmarkable = false,
  hideLabel = false,
  placeholder = "A number, or words of its title",
  listLabel = "Tasks",
  autoFocus = true,
  disabled = false,
  onPick,
  onChange,
}: {
  project: string;
  label: string;
  help: string;
  value: string;
  /** The longest key the request takes. */
  max: number;
  /** Suggest open tasks alone. */
  openOnly?: boolean;
  /** Suggest the tasks alone that can be added to the benchmarks. */
  benchmarkable?: boolean;
  hideLabel?: boolean;
  placeholder?: string;
  /** The found tasks' name, for assistive technology. */
  listLabel?: string;
  autoFocus?: boolean;
  disabled?: boolean;
  /** Takes the task picked instead of filling its key. */
  onPick?: (taskKey: string) => void;
  onChange: (text: string) => void;
}) {
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [picked, setPicked] = useState<Found>();
  const text = value.trim();
  const { tasks, failed, searching } = useSuggestions(project, text, openOnly, benchmarkable);
  const listed = open && text !== "";
  const at = Math.min(active, tasks.length - 1);
  const pick = (task: Found) => {
    setOpen(false);
    if (onPick) {
      onPick(task.key);
      return;
    }
    setPicked(task);
    onChange(task.key);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    const task = tasks[at];
    if (step !== undefined) {
      event.preventDefault();
      setOpen(true);
      setActive(Math.max(0, Math.min(at + step, tasks.length - 1)));
    } else if (event.key === "Enter" && listed && task) {
      event.preventDefault(); // picks, and leaves the form to a second Enter
      pick(task);
    } else if (event.key === "Escape" && listed) {
      event.preventDefault();
      setOpen(false);
    }
  };
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <div className="relative">
        <Field label={label} hideLabel={hideLabel} limit={{ value, max }}>
          <Input
            mono={!onPick}
            autoFocus={autoFocus}
            disabled={disabled}
            role="combobox"
            autoComplete="off"
            aria-expanded={listed}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={listed && tasks[at] ? `${listId}-${String(at)}` : undefined}
            value={value}
            placeholder={placeholder}
            onChange={(event) => {
              setPicked(undefined);
              setActive(0);
              setOpen(true);
              onChange(event.target.value);
            }}
            onBlur={() => {
              setOpen(false);
            }}
            onKeyDown={onKeyDown}
          />
        </Field>
        {listed && (
          <ul
            id={listId}
            role="listbox"
            aria-label={listLabel}
            className={cn(
              POPOVER_SURFACE,
              "absolute inset-x-0 top-full z-30 mt-1 flex max-h-80 flex-col gap-0.5 overflow-y-auto p-1 text-sm",
            )}
          >
            {tasks.length === 0 && (
              <li className="px-2 py-1.5 text-muted-foreground">
                {failed ? "Could not search the tasks." : searching ? "Searching…" : "No match"}
              </li>
            )}
            {tasks.map((task, index) => (
              <li
                key={task.key}
                id={`${listId}-${String(index)}`}
                role="option"
                aria-selected={index === at}
                onMouseEnter={() => {
                  setActive(index);
                }}
                // Before the input's blur closes the list.
                onMouseDown={(event) => {
                  event.preventDefault();
                }}
                onClick={() => {
                  pick(task);
                }}
                className={cn(
                  MENU_ROW,
                  "cursor-pointer max-lg:min-h-11",
                  index === at && "bg-accent",
                )}
              >
                <Option
                  task={task}
                  withRepo={new Set(tasks.map((each) => taskRepo(each.key))).size > 1}
                />
              </li>
            ))}
          </ul>
        )}
      </div>
      <FieldHelp>{picked?.key === value ? picked.title : help}</FieldHelp>
    </div>
  );
}
