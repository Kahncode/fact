import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { InboxSideNav, type NotificationTypeChoice } from "@/components/inbox/inbox-filters";
import { InboxList, Truncated } from "@/components/inbox/inbox-list";
import { ItemPage, ItemPane } from "@/components/inbox/item-pane";
import {
  filterOfProblem,
  NOTIFICATION_TYPE_FILTERS,
  type NotificationTypeFilter,
  type ProblemRow,
} from "@/components/inbox/model";
import { ProblemRows } from "@/components/inbox/problem-rows";
import { StarvedProjectRows } from "@/components/inbox/starved-projects";
import { useInbox, type InboxProps } from "@/components/inbox/use-inbox";
import { useProblemsToFix, type ProblemsToFix } from "@/components/inbox/use-problems-to-fix";
import { useStarvedProjects } from "@/components/inbox/use-starved-projects";
import { PageTitle, SidebarSlot, WithSidebar } from "@/components/page";
import { Empty, ErrorState, Loading } from "@/components/states";
import { ProjectAccess } from "@/lib/access";

// The inbox (docs/spec/ui-inbox.md, Inbox): a quiet list beside the opened item, filtered by scope, a project's Inbox
// tab or Home's across projects. One list of everything open, each row its notification type's icon (a question, a
// review, a failure, a held task; muted when it only informs), one row per task, sorted by the task's priority or by
// time. The filters, the sort and the Resolved switch are in the left sidebar (`InboxSideNav`); Resolved adds the
// resolved items, dimmed, below the open ones, so nothing open moves. Below `lg` (docs/design/patterns.md, The narrow
// layout) one pane shows at a time: the list, the sidebar one button above it, or the opened item in its place. A
// project's Inbox is every reader's (a viewer, a public view's visitor): its answers are disabled and nothing is
// marked read for them. Across projects, each item is shown with its own project's access.

const NO_COUNTS: Record<NotificationTypeFilter, undefined> = {
  action: undefined,
  instruction: undefined,
  prs_ready: undefined,
  error: undefined,
  warning: undefined,
  info: undefined,
};

function emptyText(notificationType: NotificationTypeChoice): string {
  if (notificationType === "all") return "Nothing in your inbox";
  const filter: { label: string; empty?: string } = NOTIFICATION_TYPE_FILTERS[notificationType];
  return filter.empty ?? `No ${filter.label.toLowerCase()}`;
}

type InboxState = ReturnType<typeof useInbox>;

export function Inbox(props: InboxProps) {
  const { project, selected } = props;
  const inbox = useInbox(props);
  const { item, detail, narrow, found } = inbox;
  const starved = useStarvedProjects(project);
  const toFix = useProblemsToFix(project);
  const { problems } = toFix;
  // a problem not read yet, or that could not be, may be there: the inbox is not empty
  const none = starved.length + problems.length === 0 && !toFix.isPending && !toFix.error;
  const title = <PageTitle title="Inbox" />;
  const pane = <Opened inbox={inbox} project={project} />;

  if (detail !== undefined) {
    return (
      <ItemPage scope={project}>
        {item.opened ? pane : <Loading label="Loading the item…" />}
      </ItemPage>
    );
  }
  // Nothing open at all: no controls, no list and no pane, only the sketch, across the whole width.
  if (found.list.data?.length === 0 && !item.opened && none) {
    return (
      <>
        {title}
        <div className="w-full">
          <Empty title="Nothing in your inbox" sketch="coffee" size="page">
            You&apos;re free!
          </Empty>
        </div>
      </>
    );
  }
  const sidebar = <Controls inbox={inbox} starved={starved.length} problems={problems} />;
  const items = <Items {...{ inbox, project, selected, starved, toFix }} />;
  if (narrow) {
    return (
      <WithSidebar title={title} sidebar={sidebar}>
        {items}
      </WithSidebar>
    );
  }
  return (
    <Panes title={title} sidebar={sidebar} items={items}>
      {pane}
    </Panes>
  );
}

/**
 * The sidebar. A project with a problem to fix is a row too, which All and its severity count; so is a starved one, a
 * warning.
 */
function Controls({
  inbox: { controls, found },
  starved,
  problems,
}: {
  inbox: InboxState;
  starved: number;
  problems: readonly ProblemRow[];
}) {
  const { counts, total } = found;
  const errors = problems.filter((each) => filterOfProblem(each) === "error").length;
  const warnings = problems.length - errors + starved;
  return (
    <InboxSideNav
      value={controls.notificationType}
      counts={
        counts
          ? { ...counts, error: counts.error + errors, warning: counts.warning + warnings }
          : NO_COUNTS
      }
      total={total === undefined ? undefined : total + problems.length + starved}
      onChange={controls.setNotificationType}
      sort={controls.sort}
      onSort={controls.setSort}
      resolved={controls.resolved}
      onResolved={controls.setResolved}
      className="lg:top-4 lg:w-auto"
    />
  );
}

/** The problems a filter lists, and whether it could list one that is not read. */
function problemsUnder(notificationType: NotificationTypeChoice, toFix: ProblemsToFix) {
  const all = notificationType === "all";
  return {
    problemsShown: toFix.problems.filter(
      (each) => all || filterOfProblem(each) === notificationType,
    ),
    unread:
      (toFix.isPending || toFix.error !== null) &&
      (all || notificationType === "error" || notificationType === "warning"),
  };
}

/** Why the problems' rows are missing: their read failed, or, with nothing else to list (`loading`), is on its way. */
function ProblemsNotRead({ toFix, loading }: { toFix: ProblemsToFix; loading: boolean }) {
  if (toFix.error) {
    return (
      <ErrorState
        message="Could not load the projects' problems"
        error={toFix.error}
        onRetry={toFix.retry}
      />
    );
  }
  return toFix.isPending && loading ? <Loading label="Loading the inbox…" /> : null;
}

/** The list: the projects with a problem to fix, then every row, the starved projects (a warning) after the open ones; across projects each names its own. */
function Items({
  inbox: { controls, found, stored, cursor, open, nameOf },
  project,
  selected,
  starved,
  toFix,
}: {
  inbox: InboxState;
  project: string | undefined;
  selected: number | undefined;
  starved: ReturnType<typeof useStarvedProjects>;
  toFix: ProblemsToFix;
}) {
  const { notificationType, setNotificationType } = controls;
  const all = notificationType === "all";
  const starvedShown = starved.length > 0 && (all || notificationType === "warning");
  const { problemsShown, unread } = problemsUnder(notificationType, toFix);
  const nothingElse = found.list.isSuccess && found.rows.length === 0 && !starvedShown;
  return (
    <section aria-label="Inbox items" className="flex min-w-0 flex-col gap-3">
      <ProblemsNotRead toFix={toFix} loading={unread && nothingElse} />
      <ProblemRows problems={problemsShown} />
      <InboxList
        list={found.list}
        rows={found.rows}
        taskOf={found.taskOf}
        empty={emptyText(notificationType)}
        hideEmpty={problemsShown.length > 0 || unread}
        starved={
          starvedShown ? (
            <StarvedProjectRows projects={starved} showProject={project === undefined} />
          ) : undefined
        }
        onClear={
          all
            ? undefined
            : () => {
                setNotificationType("all");
              }
        }
        projectOf={project === undefined ? nameOf : undefined}
        cursor={cursor}
        selected={selected}
        onOpen={open}
      />
      <Truncated shown={found.list.data?.length} total={stored} />
    </section>
  );
}

/** The opened item, if any, as its project's role sees it. */
function Opened({
  inbox: { item, nameOf, accessOf },
  project,
}: {
  inbox: InboxState;
  project: string | undefined;
}) {
  const { opened } = item;
  if (!opened) return null;
  return (
    <OpenedAccess
      across={project === undefined}
      access={opened.project_id == null ? "admin" : accessOf(opened)}
    >
      <ItemPane
        item={opened}
        run={item.run}
        project={project ?? nameOf(opened.project_id)}
        note={item.note}
        onNote={item.setNote}
        onDecide={item.decide}
        answering={item.answering}
        error={item.error}
        confirm={item.confirm}
        stopping={item.stopping}
        onStopping={item.setStopping}
      />
    </OpenedAccess>
  );
}

/**
 * From `lg`: the sidebar, level with the title, then the list and the opened item side by side, in columns whose widths
 * never follow what they hold: switching filters, loading or an empty list moves nothing. The title's row keeps its own
 * height: a sidebar taller than a short list grows the list's row, never the gap above the list.
 */
function Panes({
  title,
  sidebar,
  items,
  children,
}: {
  title: ReactNode;
  sidebar: ReactNode;
  items: ReactNode;
  /** The opened item. */
  children: ReactNode;
}) {
  return (
    <div className="relative grid w-full grid-cols-[13rem_clamp(min(16rem,40%),30%,23.75rem)_minmax(0,1fr)] grid-rows-[auto_1fr] items-start gap-6 min-[108rem]:grid-cols-[clamp(min(16rem,40%),34%,26rem)_minmax(0,1fr)]">
      <SidebarSlot className="col-start-1 row-span-2 row-start-1 lg:w-auto min-[108rem]:w-52">
        {sidebar}
      </SidebarSlot>
      <div className="col-span-2 col-start-2 min-[108rem]:col-start-1">{title}</div>
      {items}
      <div className="sticky top-4 min-w-0">{children}</div>
    </div>
  );
}

/** The opened item as its project's role sees it, across projects; in a project's Inbox, the project's own access. */
function OpenedAccess({
  across,
  access,
  children,
}: {
  across: boolean;
  access: Schemas["ProjectOut"]["access"] | undefined;
  children: ReactNode;
}) {
  return across ? <ProjectAccess access={access}>{children}</ProjectAccess> : <>{children}</>;
}
