import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState } from "react";

import { searchQuery } from "@/api/queries";
import { useStartAnyRun } from "@/api/task-queries";
import { commandItems, type Command, type CommandItem } from "@/lib/commands";
import { isShortcut } from "@/lib/keys";
import { cn } from "@/lib/utils";

const DEBOUNCE_MS = 150;

/** `text` once it stopped changing for a moment, so a search is not sent on every key press. */
function useSettled(text: string): string {
  const [settled, setSettled] = useState(text);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSettled(text);
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [text]);
  return settled;
}

/** `/` (a page shortcut) or Ctrl/⌘+K (even while typing) focuses the box. */
function useFocusKeys(input: React.RefObject<HTMLInputElement | null>) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const commandK = (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k";
      if (!commandK && !(event.key === "/" && isShortcut(event))) return;
      event.preventDefault();
      input.current?.focus();
      input.current?.select();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, [input]);
}

function useRunCommand(onError: (message: string) => void) {
  const navigate = useNavigate();
  const start = useStartAnyRun();
  return (command: Command) => {
    if (command.kind === "go") {
      void navigate(command.target);
      return;
    }
    start.mutate(command, {
      onSuccess: (started) =>
        void navigate({
          to: "/$project/runs/$runId",
          params: { project: command.project, runId: started.run_id },
        }),
      onError: (error) => {
        onError(error.message);
      },
    });
  };
}

/** The box's state: its text, whether its list is open, the highlighted item, and the keys that move and choose. */
function useCommandBox(input: React.RefObject<HTMLInputElement | null>) {
  const { project } = useParams({ strict: false });
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [error, setError] = useState<string>();
  const settled = useSettled(text);
  const found = useQuery(searchQuery(settled));
  // Only the results for the text as it is now: Enter must never choose from an earlier text's results.
  const current = settled === text && text.trim() !== "";
  const items = commandItems(text, project, current ? found.data : undefined);
  const at = Math.min(active, items.length - 1);
  const runCommand = useRunCommand(setError);

  const close = () => {
    setOpen(false);
    setText("");
    setActive(0);
    input.current?.blur();
  };
  const choose = (item: CommandItem | undefined) => {
    if (!item) return;
    close();
    runCommand(item.command);
  };
  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    const step = ({ ArrowDown: 1, ArrowUp: -1 } as Record<string, number | undefined>)[event.key];
    if (step !== undefined) {
      event.preventDefault();
      setOpen(true);
      setActive(Math.min(Math.max(at + step, 0), items.length - 1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      choose(items[at]);
    } else if (event.key === "Escape") {
      close();
    }
  };
  const onTextChange = (value: string) => {
    setText(value);
    setActive(0);
    setOpen(true);
    setError(undefined);
  };
  const searching = settled !== text || found.isFetching;
  return {
    text,
    open,
    setOpen,
    items,
    at,
    setActive,
    error,
    searching,
    choose,
    onKeyDown,
    onTextChange,
  };
}

/**
 * The header's search and command box (docs/spec/11-ui-and-notifications.md, Pages and URLs): finds projects, tasks
 * and runs, and lists actions. Arrow keys move through the list, Enter runs the highlighted item, Escape leaves.
 */
export function CommandBox() {
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();
  const box = useCommandBox(input);
  useFocusKeys(input);
  return (
    <div className="relative flex min-w-0 flex-1 items-center sm:max-w-80">
      <input
        ref={input}
        type="search"
        role="combobox"
        aria-label="Search"
        aria-expanded={box.open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={
          box.open && box.items[box.at] ? `${listId}-${String(box.at)}` : undefined
        }
        placeholder="Search or jump to…"
        value={box.text}
        onChange={(event) => {
          box.onTextChange(event.target.value);
        }}
        onFocus={() => {
          box.setOpen(true);
        }}
        onBlur={() => {
          box.setOpen(false);
        }}
        onKeyDown={box.onKeyDown}
        className="h-9 w-full min-w-0 rounded-md border bg-card pr-8 pl-3 text-sm placeholder:text-muted-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
      />
      <kbd className="pointer-events-none absolute right-2 rounded-sm border px-1.5 text-xs text-muted-foreground">
        /
      </kbd>
      {box.open && (
        <CommandList
          id={listId}
          items={box.items}
          active={box.at}
          searching={box.searching}
          onHover={box.setActive}
          onChoose={box.choose}
        />
      )}
      {box.error && (
        <p
          role="alert"
          className="absolute top-full right-0 mt-1 rounded-md border bg-popover px-3 py-2 text-sm text-status-failed shadow-md"
        >
          {box.error}
        </p>
      )}
    </div>
  );
}

function CommandList({
  id,
  items,
  active,
  searching,
  onHover,
  onChoose,
}: {
  id: string;
  items: CommandItem[];
  active: number;
  searching: boolean;
  onHover: (index: number) => void;
  onChoose: (item: CommandItem) => void;
}) {
  return (
    <ul
      id={id}
      role="listbox"
      aria-label="Results"
      className="absolute top-full right-0 z-50 mt-1 max-h-96 w-[min(28rem,calc(100vw-2rem))] overflow-y-auto rounded-md border bg-popover py-1 text-sm shadow-md"
    >
      {items.length === 0 && (
        <li className="px-3 py-2 text-muted-foreground">{searching ? "Searching…" : "No match"}</li>
      )}
      {items.map((item, index) => (
        <li
          key={item.id}
          id={`${id}-${String(index)}`}
          role="option"
          aria-selected={index === active}
          onMouseEnter={() => {
            onHover(index);
          }}
          // Before the input's blur closes the list.
          onMouseDown={(event) => {
            event.preventDefault();
          }}
          onClick={() => {
            onChoose(item);
          }}
          className={cn(
            "flex cursor-pointer items-baseline gap-2 px-3 py-1.5",
            index === active && "bg-accent",
          )}
        >
          {(index === 0 || items[index - 1]?.group !== item.group) && (
            <span className="w-16 shrink-0 text-xs text-muted-foreground">{item.group}</span>
          )}
          {index > 0 && items[index - 1]?.group === item.group && (
            <span className="w-16 shrink-0" />
          )}
          <span className={cn("min-w-0 truncate", item.group !== "Actions" && "font-mono")}>
            {item.label}
          </span>
          {item.detail && (
            <span className="min-w-0 truncate text-xs text-muted-foreground">{item.detail}</span>
          )}
        </li>
      ))}
    </ul>
  );
}
