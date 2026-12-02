import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState } from "react";

import type { Schemas } from "@/api/client";
import { projectsQuery, searchQuery } from "@/api/queries";
import { useSyncTask } from "@/api/task-label-queries";
import { Kbd } from "@/components/ui/chip";
import { Input } from "@/components/ui/input";
import { MENU_ROW } from "@/components/ui/menu";
import { POPOVER_SURFACE } from "@/components/ui/surface";
import { allowed as allowedBy, useAllowed } from "@/lib/access";
import { commandItems, type Command, type CommandItem } from "@/lib/commands";
import { usePageActionList } from "@/lib/page-actions";
import { useRecent } from "@/lib/recent";
import { EVERYWHERE, useShortcuts } from "@/lib/shortcuts";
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

/** `/` (a page shortcut) or Ctrl/⌘+K (even while typing, as a combination is never text) focuses the box. */
function useFocusKeys(input: React.RefObject<HTMLInputElement | null>) {
  const focus = () => {
    input.current?.focus();
    input.current?.select();
  };
  useShortcuts(EVERYWHERE, [
    { keys: ["/"], label: "Search or run a command", run: focus },
    { keys: ["Mod+k"], label: "Search or run a command", run: focus },
  ]);
}

function useRunCommand() {
  const navigate = useNavigate();
  return (command: Command) => {
    if (command.commandType === "go") {
      void navigate(command.target);
      return;
    }
    command.run();
  };
}

/** The project whose repositories hold `repo` (case-insensitive, as GitHub names are). */
function projectOfRepo(
  projects: readonly Schemas["ProjectOut"][],
  repo: string,
): string | undefined {
  const wanted = repo.toLowerCase();
  return projects.find((known) =>
    [known.home_repo, ...known.repositories.map((r) => r.full_name)].some(
      (name) => name.toLowerCase() === wanted,
    ),
  )?.name;
}

/** Sync from GitHub: open the task's page at once, and sync the issue into the mirror meanwhile. */
function useSync() {
  const navigate = useNavigate();
  const syncTask = useSyncTask();
  return (project: string, key: string) => {
    void navigate({ to: "/projects/$project/tasks/$key", params: { project, key } });
    syncTask(project, key);
  };
}

/** What the box lists for `text`: the search's results for that text alone, the recent items, the page's actions. */
function useItems(text: string, open: boolean) {
  const { project } = useParams({ strict: false });
  // signed out, the search across projects and the project list are not public; nothing is offered the viewer may not do
  const allowed = useAllowed();
  const settled = useSettled(text);
  const found = useQuery({
    ...searchQuery(settled),
    enabled: settled.trim() !== "" && allowed.signedIn,
  });
  // Only the results for the text as it is now: Enter must never choose from an earlier text's results.
  const current = settled === text && text.trim() !== "";
  const recent = useRecent();
  const actions = usePageActionList();
  // Outside a project, every project's pages are listed once there is text; a key names its project by repository.
  const projects = useQuery({
    ...projectsQuery,
    enabled: open && text.trim() !== "" && allowed.signedIn,
  });
  const sync = useSync();
  const items = commandItems(text, {
    project,
    projects: project
      ? []
      : (projects.data ?? []).map((known) => ({
          name: known.name,
          allowed: allowedBy({ access: known.access, signedIn: true }),
        })),
    recent,
    actions,
    found: current ? found.data : undefined,
    projectOfRepo: (repo) => projectOfRepo(projects.data ?? [], repo),
    sync,
    allowed,
  });
  return { items, settled, found };
}

/** The box's state: its text, whether its list is open, the highlighted item, and the keys that move and choose. */
function useCommandBox(input: React.RefObject<HTMLInputElement | null>) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const { items, settled, found } = useItems(text, open);
  const at = Math.min(active, items.length - 1);
  const runCommand = useRunCommand();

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
  };
  const searching = settled !== text || found.isFetching;
  return {
    text,
    open,
    setOpen,
    items,
    at,
    setActive,
    searching,
    choose,
    onKeyDown,
    onTextChange,
  };
}

/**
 * The header's search and command box (docs/spec/11-ui-and-notifications.md, Keyboard and search): finds projects,
 * tasks, runs and pages, lists the recent tasks and runs before any text, and the open page's actions. Arrow keys move
 * through the list, Enter runs the highlighted item, Escape leaves.
 */
export function CommandBox() {
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();
  const box = useCommandBox(input);
  useFocusKeys(input);
  return (
    <div className="relative flex min-w-0 flex-1 items-center sm:max-w-80">
      <Input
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
        className="pr-8"
      />
      <Kbd className="pointer-events-none absolute right-2">/</Kbd>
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
    </div>
  );
}

// A combobox's list, not a `Popover`: the focus stays in the field while the arrows move the active option
// (docs/web/design/DESIGN.md, Popover's row). It takes the popover's surface on the dropdown layer.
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
      className={cn(
        POPOVER_SURFACE,
        "absolute top-full right-0 z-30 mt-1 flex max-h-96 w-[min(28rem,calc(100vw-2rem))] flex-col gap-0.5 overflow-y-auto p-1 text-sm",
      )}
    >
      {items.length === 0 && (
        <li className="px-2 py-1.5 text-muted-foreground">
          {searching ? "Searching…" : "No match"}
        </li>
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
          className={cn(MENU_ROW, "cursor-pointer items-baseline", index === active && "bg-accent")}
        >
          {(index === 0 || items[index - 1]?.group !== item.group) && (
            <span className="w-16 shrink-0 text-xs text-muted-foreground">{item.group}</span>
          )}
          {index > 0 && items[index - 1]?.group === item.group && (
            <span className="w-16 shrink-0" />
          )}
          <span
            className={cn(
              "min-w-0 shrink-0 truncate",
              (item.group === "Tasks" || item.group === "Runs" || item.group === "Recent") &&
                "max-w-[45%] font-mono",
              item.done && "text-muted-foreground",
            )}
          >
            {item.label}
          </span>
          {item.detail && (
            <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">
              {item.detail}
            </span>
          )}
          {(item.project ?? item.meta) && (
            <span className="ml-auto shrink-0 text-xs text-muted-foreground">
              {[item.project, item.meta].filter(Boolean).join(" · ")}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}
