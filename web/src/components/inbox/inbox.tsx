import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { InboxSideNav, type NotificationTypeChoice } from "@/components/inbox/inbox-filters";
import { InboxList } from "@/components/inbox/inbox-list";
import { ItemPage, ItemPane } from "@/components/inbox/item-pane";
import {
  filterOfProblem,
  NOTIFICATION_TYPE_FILTERS,
  type ProblemRow,
} from "@/components/inbox/model";
import { ProblemRows } from "@/components/inbox/problem-rows";
import { InboxSearchButton, InboxSearchField } from "@/components/inbox/search-field";
import { useInbox, type InboxProps } from "@/components/inbox/use-inbox";
import { useProblemsToFix, type ProblemsToFix } from "@/components/inbox/use-problems-to-fix";
import { PageTitle, SidebarSlot, WithSidebar } from "@/components/page";
import { Empty, ErrorState, Loading } from "@/components/states";
import { ProjectAccess } from "@/lib/access";
import { holdsWords, type InboxControls } from "@/lib/inbox-search";

// The inbox (docs/spec/ui-inbox.md, Inbox): a quiet list beside the opened item, filtered by scope, a project's Inbox
// tab or Home's across projects. One list of everything open, each row its notification type's icon (a question, a
// review, a failure, a held task; muted when it only informs), one row per task, sorted by the task's priority or by
// time. The filters, the sort and the Resolved switch are in the left sidebar (`InboxSideNav`); Resolved adds the
// resolved items, dimmed, below the open ones, so nothing open moves. Below `lg` (docs/design/patterns.md, The narrow
// layout) one pane shows at a time: the list, the sidebar and the search each one button above it, or the opened item
// in its place. A project's Inbox is every reader's (a viewer, a public view's visitor): its answers are disabled and
// nothing is marked read for them. Across projects, each item is shown with its own project's access.

function emptyText(notificationType: NotificationTypeChoice, asked: string): string {
  if (asked) return `No item matches "${asked}"`;
  if (notificationType === "all") return "Nothing in your inbox";
  const filter: { label: string; empty?: string } = NOTIFICATION_TYPE_FILTERS[notificationType];
  return filter.empty ?? `No ${filter.label.toLowerCase()}`;
}

type InboxState = ReturnType<typeof useInbox>;

export function Inbox(props: InboxProps) {
  const { project, selected, controls } = props;
  const inbox = useInbox(props);
  const { item, detail, narrow, found, search } = inbox;
  const toFix = useProblemsToFix(project);
  // a problem not read yet, or that could not be, may be there: the inbox is not empty
  const none = toFix.problems.length === 0 && !toFix.isPending && !toFix.error;
  const problems = toFix.problems.filter((each) => holdsWords(each.headline, found.asked));
  const title = <PageTitle title="Inbox" />;
  const pane = <Opened inbox={inbox} project={project} />;

  if (detail !== undefined) {
    return (
      <ItemPage scope={project} controls={controls}>
        {item.opened ? pane : <Loading label="Loading the item…" />}
      </ItemPage>
    );
  }
  // Nothing open at all: no controls, no list and no pane, only the sketch, across the whole width.
  if (nothingOpen(controls, found) && !item.opened && none) {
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
  const sidebar = <Controls {...{ inbox, controls, problems }} />;
  const items = (
    <Items {...{ inbox, controls, project, selected }} toFix={{ ...toFix, problems }} />
  );
  if (narrow) {
    return (
      <WithSidebar
        title={title}
        sidebar={sidebar}
        toolbar={<InboxSearchButton open={search.shown} onToggle={search.toggle} />}
      >
        <div className="flex flex-col gap-3">
          {search.shown && (
            <InboxSearchField
              value={search.text}
              onChange={search.type}
              focused={search.text === ""}
            />
          )}
          {items}
        </div>
      </WithSidebar>
    );
  }
  const titleRow = (
    <div className="flex items-center justify-between gap-6">
      {title}
      <InboxSearchField
        value={search.text}
        onChange={search.type}
        className="w-70 shrink-0 [&_input]:w-full"
      />
    </div>
  );
  return (
    <Panes title={titleRow} sidebar={sidebar} items={items}>
      {pane}
    </Panes>
  );
}

/** Nothing is open at all, nor is a resolved item asked for and listed: the controls would have nothing to act on. */
function nothingOpen({ q, filter, resolved }: InboxControls, found: InboxState["found"]): boolean {
  if (!found.loaded || q || found.asked || found.counts?.all !== 0) return false;
  return !resolved || (filter === undefined && found.total === 0);
}

/** The sidebar. A project with a problem to fix is a row too, which All and its severity count. */
function Controls({
  inbox: { set, found },
  controls,
  problems,
}: {
  inbox: InboxState;
  controls: InboxControls;
  problems: readonly ProblemRow[];
}) {
  const { counts } = found;
  const errors = problems.filter((each) => filterOfProblem(each) === "error").length;
  const warnings = problems.length - errors;
  return (
    <InboxSideNav
      value={controls.filter ?? "all"}
      counts={
        counts && {
          ...counts,
          all: counts.all + problems.length,
          error: counts.error + errors,
          warning: counts.warning + warnings,
        }
      }
      onChange={set.setFilter}
      sort={controls.sort ?? "priority"}
      onSort={set.setSort}
      resolved={controls.resolved ?? false}
      onResolved={set.setResolved}
      className="max-lg:flex-1 lg:top-4 lg:w-auto"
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

/** The list: the projects with a problem to fix, then every row; across projects each names its own. */
function Items({
  inbox: { set, found, cursor, open, nameOf },
  controls,
  project,
  selected,
  toFix,
}: {
  inbox: InboxState;
  controls: InboxControls;
  project: string | undefined;
  selected: number | undefined;
  toFix: ProblemsToFix;
}) {
  const notificationType = controls.filter ?? "all";
  const narrowed = notificationType !== "all" || found.asked !== "";
  const { problemsShown, unread } = problemsUnder(notificationType, toFix);
  const nothingElse = found.loaded && found.rows.length === 0;
  return (
    <section aria-label="Inbox items" className="flex min-w-0 flex-col gap-3">
      <ProblemsNotRead toFix={toFix} loading={unread && nothingElse} />
      <ProblemRows problems={problemsShown} />
      <InboxList
        found={found}
        empty={emptyText(notificationType, found.asked)}
        hideEmpty={problemsShown.length > 0 || unread}
        onClear={narrowed ? set.clear : undefined}
        projectOf={project === undefined ? nameOf : undefined}
        cursor={cursor}
        selected={selected}
        onOpen={open}
      />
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
