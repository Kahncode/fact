import { Link, useLocation } from "@tanstack/react-router";
import { useCallback, useEffect, useState } from "react";

import { ProjectMenuRow } from "@/components/projects/project-summary";
import { useProjectSummaries } from "@/components/projects/summary";
import { Input } from "@/components/ui/input";
import { Menu, MenuFooter, MenuItem, MenuSeparator } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { OPEN_SWITCHER } from "@/lib/shortcuts";
import { tabRoute } from "@/lib/switch-tab";

// The project switcher (docs/spec/11-ui-and-notifications.md, Pages and URLs): first in the header on every page. It
// names where you are (Home, or the project with how many of its tasks need you) and opens Home, every project as the
// user home's cards show it, and All projects. Picking a project keeps the tab you are on. `g p` opens it. It is the
// switcher shape of the shared menu (a search field, the list, a footer action) in a `Popover`.

function Caret() {
  return (
    <svg aria-hidden="true" viewBox="0 0 16 16" className="size-3.5 shrink-0" fill="currentColor">
      <path d="M4 6l4 4 4-4z" />
    </svg>
  );
}

function Count({ value }: { value: number }) {
  return value > 0 ? (
    <span className="rounded-md bg-sage px-1.5 font-mono text-xs font-bold text-primary-foreground">
      {value}
      <span className="sr-only"> need you</span>
    </span>
  ) : null;
}

function useOpenEvent(open: () => void) {
  useEffect(() => {
    window.addEventListener(OPEN_SWITCHER, open);
    return () => {
      window.removeEventListener(OPEN_SWITCHER, open);
    };
  }, [open]);
}

function HomeItem({
  current,
  total,
  onPick,
}: {
  current: boolean;
  total: number;
  onPick: () => void;
}) {
  return (
    <MenuItem asChild className="aria-[current=true]:bg-sage-soft">
      <Link to="/" aria-current={current ? "true" : undefined} onClick={onPick}>
        <span className="flex-1">
          <span className="block font-heading font-semibold">Home</span>
          <span className="text-xs text-ink-muted">Your inbox across projects</span>
        </span>
        <Count value={total} />
      </Link>
    </MenuItem>
  );
}

/** The projects matching `filter`, each linking to the tab you are on. */
function ProjectList({
  summaries,
  filter,
  current,
  onPick,
}: {
  summaries: ReturnType<typeof useProjectSummaries>;
  filter: string;
  current: string | undefined;
  onPick: () => void;
}) {
  const { pathname } = useLocation();
  const { projects } = summaries;
  const shown = summaries.summaries.filter((summary) =>
    summary.project.name.toLowerCase().includes(filter.trim().toLowerCase()),
  );
  const to = tabRoute(pathname, current);
  return (
    <>
      {projects.isPending && (
        <p className="px-2 py-1.5 text-muted-foreground">Loading the projects…</p>
      )}
      {projects.isError && (
        <p className="px-2 py-1.5 text-status-failed">Could not load the projects.</p>
      )}
      {projects.data && shown.length === 0 && (
        <p className="px-2 py-1.5 text-muted-foreground">No project matches.</p>
      )}
      <div className="flex max-h-[60vh] flex-col gap-0.5 overflow-y-auto">
        {shown.map((summary) => (
          <ProjectMenuRow
            key={summary.project.id}
            summary={summary}
            link={{ to, params: { project: summary.project.name } }}
            current={summary.project.name === current}
            onPick={onPick}
          />
        ))}
      </div>
    </>
  );
}

/** The open menu: a search over the projects, Home, each project on the tab you are on, and All projects. */
function SwitcherMenu({
  current,
  summaries,
  onPick,
}: {
  current: string | undefined;
  summaries: ReturnType<typeof useProjectSummaries>;
  onPick: () => void;
}) {
  const [filter, setFilter] = useState("");
  const total = summaries.summaries.reduce((sum, summary) => sum + summary.needsYou, 0);
  return (
    <Menu label="Switch project">
      <Input
        size="sm"
        autoFocus
        aria-label="Find a project"
        placeholder="Find a project…"
        value={filter}
        onChange={(event) => {
          setFilter(event.target.value);
        }}
        // Home and End stay the field's own; the arrow keys go on to the menu's rows
        onKeyDown={(event) => {
          if (event.key === "Home" || event.key === "End") event.stopPropagation();
        }}
        className="mb-1"
      />
      <HomeItem current={current === undefined} total={total} onPick={onPick} />
      <MenuSeparator />
      <ProjectList summaries={summaries} filter={filter} current={current} onPick={onPick} />
      <MenuFooter className="p-1">
        <MenuItem asChild className="font-medium text-sage-ink">
          <Link to="/projects" onClick={onPick}>
            All projects →
          </Link>
        </MenuItem>
      </MenuFooter>
    </Menu>
  );
}

export function ProjectSwitcher({ current }: { current: string | undefined }) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => {
    setOpen(false);
  }, []);
  const show = useCallback(() => {
    setOpen(true);
  }, []);
  const summaries = useProjectSummaries();
  useOpenEvent(show);
  const here = summaries.summaries.find((summary) => summary.project.name === current);
  const total = summaries.summaries.reduce((sum, summary) => sum + summary.needsYou, 0);
  return (
    <Popover
      open={open}
      onClose={close}
      rootClassName="min-w-0"
      className="w-80"
      trigger={
        <button
          type="button"
          aria-haspopup="menu"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
          }}
          className="flex max-w-full min-w-0 items-center gap-2 rounded-md px-2 py-1 font-heading text-lg font-semibold hover:bg-accent"
        >
          <span className="truncate">{current ?? "Home"}</span>
          <Count value={current === undefined ? total : (here?.needsYou ?? 0)} />
          <Caret />
        </button>
      }
    >
      <SwitcherMenu current={current} summaries={summaries} onPick={close} />
    </Popover>
  );
}
