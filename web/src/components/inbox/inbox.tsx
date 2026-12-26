import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { problemsToFixQuery } from "@/api/queries";
import { InboxSideNav, type NotificationTypeChoice } from "@/components/inbox/inbox-filters";
import { InboxList, Truncated } from "@/components/inbox/inbox-list";
import { ItemPage, ItemPane } from "@/components/inbox/item-pane";
import {
  NOTIFICATION_TYPE_FILTERS,
  type NotificationTypeFilter,
  type ProblemRow,
} from "@/components/inbox/model";
import { ProblemRows } from "@/components/inbox/problem-rows";
import { StarvedProjectRows } from "@/components/inbox/starved-projects";
import { useInbox, type InboxProps } from "@/components/inbox/use-inbox";
import { useStarvedProjects } from "@/components/inbox/use-starved-projects";
import { PageTitle, SidebarSlot, WithSidebar } from "@/components/page";
import { Empty, Loading } from "@/components/states";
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
  run_failed: undefined,
  task_filed: undefined,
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
  // a project's own problems are in its banner, never in its Inbox
  const problems = useQuery({ ...problemsToFixQuery, enabled: project === undefined }).data ?? [];
  const besides = starved.length + problems.length;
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
  if (found.list.data?.length === 0 && !item.opened && besides === 0) {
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
  const sidebar = <Controls inbox={inbox} problems={problems.length} />;
  const items = <Items {...{ inbox, project, selected, starved, problems }} />;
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

function Controls({
  inbox: { controls, found },
  problems,
}: {
  inbox: InboxState;
  problems: number;
}) {
  return (
    <InboxSideNav
      value={controls.notificationType}
      counts={found.counts ?? NO_COUNTS}
      total={found.total === undefined ? undefined : found.total + problems}
      onChange={controls.setNotificationType}
      sort={controls.sort}
      onSort={controls.setSort}
      resolved={controls.resolved}
      onResolved={controls.setResolved}
      className="lg:top-4 lg:w-auto"
    />
  );
}

/** The list: the projects with a problem to fix (one of All alone), the starved ones, then every row; across projects each names its own. */
function Items({
  inbox: { controls, found, stored, cursor, open, nameOf },
  project,
  selected,
  starved,
  problems,
}: {
  inbox: InboxState;
  project: string | undefined;
  selected: number | undefined;
  starved: ReturnType<typeof useStarvedProjects>;
  problems: readonly ProblemRow[];
}) {
  const { notificationType, setNotificationType } = controls;
  const all = notificationType === "all";
  return (
    <section aria-label="Inbox items" className="flex min-w-0 flex-col gap-3">
      {all && <ProblemRows problems={problems} />}
      <StarvedProjectRows projects={starved} showProject={project === undefined} />
      <InboxList
        list={found.list}
        rows={found.rows}
        taskOf={found.taskOf}
        empty={emptyText(notificationType)}
        hideEmpty={starved.length + problems.length > 0 && all}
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
 * never follow what they hold: switching filters, loading or an empty list moves nothing.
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
    <div className="relative grid w-full grid-cols-[13rem_clamp(min(16rem,40%),30%,23.75rem)_minmax(0,1fr)] items-start gap-6 min-[108rem]:grid-cols-[clamp(min(16rem,40%),34%,26rem)_minmax(0,1fr)]">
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
