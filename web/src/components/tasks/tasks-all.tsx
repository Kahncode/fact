import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CircleCheck, CircleDashed, CircleDot } from "lucide-react";

import { tasksQuery, type Task } from "@/api/task-queries";
import { followRowLink } from "@/components/data-table";
import { PullRequestLink, TrackerIcon } from "@/components/links";
import { Empty, ErrorState, Loading } from "@/components/states";
import { TaskRunLink } from "@/components/tasks/task-bits";
import { SearchNotice, TasksFilterMenus, TasksSearchBox } from "@/components/tasks/task-filters";
import { HOLD_LABELS, taskHold } from "@/lib/holds";
import { FOCUSED_ROW } from "@/lib/row-keys";
import { matchesSearch, sortTasks, STATE_LABELS, type TasksSearch } from "@/lib/tasks-search";
import { cn } from "@/lib/utils";

// The Tasks tab's All tasks view (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks), like GitHub's issue
// list: every task of fact's copy (the task mirror), open or closed, with a search, Open / Closed toggles and filter
// dropdowns, all in the URL. A row: its state circle, its title and labels, a line of what fact knows of it (key,
// priority, type and complexity, its place in the queue), and its last run and PR at the right. The whole row opens
// fact's page of the task.

/** fact's labels and the field labels, coloured by what they say; any other label is plain. */
const LABEL_TONES: [RegExp, string][] = [
  [/^fact:ready$/, "border-status-passed/40 bg-status-passed/10 text-status-passed"],
  [/^fact:needs-human$/, "border-status-waiting/60 bg-status-waiting/15 text-ink"],
  [/^fact:needs-review$/, "border-status-waiting/60 bg-status-waiting/15 text-ink"],
  [/^fact:auto-merge$/, "border-sage/50 bg-sage/10 text-sage-ink"],
  [/^type:/, "border-status-running/40 bg-status-running/10 text-status-running"],
  [/^priority:(urgent|high)$/, "border-status-failed/40 bg-status-failed/10 text-status-failed"],
];

function LabelPill({ label }: { label: string }) {
  const tone = LABEL_TONES.find(([pattern]) => pattern.test(label.toLowerCase()))?.[1];
  return (
    <li
      className={cn(
        "rounded-full border px-2 font-mono text-[11px] leading-5",
        tone ?? "bg-paper text-ink-muted",
      )}
    >
      {label}
    </li>
  );
}

function StateCircle({ task }: { task: Task }) {
  const props = { "aria-hidden": true, className: "mt-0.5 size-4 shrink-0" } as const;
  if (task.state === "closed")
    return <CircleCheck {...props} className={cn(props.className, "text-pr-merged")} />;
  if (task.state === "planned")
    return <CircleDashed {...props} className={cn(props.className, "text-ink-muted")} />;
  const tone = {
    ready: "text-status-passed",
    running: "text-status-running",
    blocked: "text-ink-muted",
    needs_human: "text-status-waiting",
  }[task.state];
  return <CircleDot {...props} className={cn(props.className, tone)} />;
}

/** Where the task stands in the queue, in a few words; nothing for a closed one. */
function queuePlace(task: Task): string | undefined {
  if (task.queue === "running") return "running";
  if (task.queue === "next") return `#${String(task.position)} in the queue`;
  if (task.queue === "held") {
    const hold = taskHold(task);
    return hold ? `held: ${HOLD_LABELS[hold].toLowerCase()}` : "held";
  }
  if (task.queue === "not_ready") return "not marked ready";
  return undefined;
}

function Row({ project, task }: { project: string; task: Task }) {
  const high = task.priority === "urgent" || task.priority === "high";
  const meta = [task.type, task.complexity, queuePlace(task)].filter(Boolean);
  const prs = task.last_run?.prs ?? [];
  return (
    <li
      data-task={task.key}
      onClick={followRowLink}
      className={cn(
        "flex cursor-pointer gap-3 border-t px-4 py-2.5 transition-colors first:border-t-0 hover:bg-paper-sunken/50",
        FOCUSED_ROW,
      )}
    >
      <StateCircle task={task} />
      <span className="sr-only">{STATE_LABELS[task.state]}</span>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <Link
            to="/$project/tasks/$key"
            params={{ project, key: task.key }}
            data-row-link
            className="min-w-0 font-medium wrap-anywhere hover:underline focus-visible:outline-none"
          >
            {task.title || task.key}
          </Link>
          {task.labels.length > 0 && (
            <ul aria-label="Labels" className="flex flex-wrap gap-1">
              {task.labels.map((label) => (
                <LabelPill key={label} label={label} />
              ))}
            </ul>
          )}
        </div>
        <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
          <span className="font-mono">{task.key}</span>
          {task.url && <TrackerIcon url={task.url} taskKey={task.key} />}
          <span className={cn("font-mono", high && "text-status-failed")}>{task.priority}</span>
          {meta.map((part) => (
            <span key={part}>· {part}</span>
          ))}
        </p>
      </div>
      <div className="hidden shrink-0 flex-col items-end gap-1 sm:flex">
        {task.last_run && <TaskRunLink project={project} run={task.last_run} />}
        {prs.length > 0 && (
          <span className="flex flex-wrap justify-end gap-2">
            {prs.map((pr) => (
              <PullRequestLink key={pr.url} pr={pr} />
            ))}
          </span>
        )}
      </div>
    </li>
  );
}

function Toggle({
  label,
  count,
  active,
  onPick,
}: {
  label: string;
  count: number | undefined;
  active: boolean;
  onPick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onPick}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-sm hover:text-ink",
        active ? "font-semibold text-ink" : "text-ink-muted",
      )}
    >
      {count ?? "–"} {label}
    </button>
  );
}

/** The fact labels the tasks carry, for the Label filter. */
function factLabels(tasks: readonly Task[]): string[] {
  const found = new Set(tasks.flatMap((task) => task.labels).filter((l) => l.startsWith("fact:")));
  return [...found].sort();
}

/** The list's header: the Open / Closed toggles, and the filter dropdowns at the right. */
function ListHeader({
  search,
  counts,
  labels,
  onSearchChange,
}: {
  search: TasksSearch;
  counts: { open: number; closed: number } | undefined;
  labels: readonly string[];
  onSearchChange: (search: TasksSearch) => void;
}) {
  return (
    <header className="flex flex-wrap items-center justify-between gap-2 border-b bg-paper-sunken/50 px-3 py-1.5">
      <div role="group" aria-label="Open or closed" className="flex gap-1">
        <Toggle
          label="Open"
          count={counts?.open}
          active={!search.closed}
          onPick={() => {
            onSearchChange({ ...search, closed: undefined });
          }}
        />
        <Toggle
          label="Closed"
          count={counts?.closed}
          active={Boolean(search.closed)}
          onPick={() => {
            onSearchChange({ ...search, closed: true, state: undefined });
          }}
        />
      </div>
      <TasksFilterMenus search={search} labels={labels} onChange={onSearchChange} />
    </header>
  );
}

export function AllTasks({
  project,
  search,
  onSearchChange,
}: {
  project: string;
  search: TasksSearch;
  onSearchChange: (search: TasksSearch) => void;
}) {
  const tasks = useQuery(tasksQuery(project, "all"));
  const matching = (tasks.data ?? []).filter((task) => matchesSearch(task, search));
  const closed = matching.filter((task) => task.state === "closed");
  const open = matching.filter((task) => task.state !== "closed");
  const shown = sortTasks(search.closed ? closed : open, search.sort);
  const counts = tasks.data && { open: open.length, closed: closed.length };
  return (
    <div className="flex flex-col gap-3">
      <TasksSearchBox search={search} onChange={onSearchChange} />
      <SearchNotice project={project} search={search} />
      <section aria-label="All tasks" className="overflow-hidden rounded-md border bg-card">
        <ListHeader
          search={search}
          counts={counts}
          labels={factLabels(tasks.data ?? [])}
          onSearchChange={onSearchChange}
        />
        {tasks.isPending && <Loading label="Loading tasks…" />}
        {tasks.isError && (
          <div className="p-3">
            <ErrorState message="Could not load the tasks." onRetry={() => void tasks.refetch()} />
          </div>
        )}
        {tasks.data && shown.length === 0 && (
          <Empty title={search.closed ? "No closed tasks match" : "No open tasks match"} />
        )}
        {shown.length > 0 && (
          <ul aria-label="Tasks">
            {shown.map((task) => (
              <Row key={task.key} project={project} task={task} />
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
