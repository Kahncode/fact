import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";

import { notificationCountQuery, projectsQuery, type NotificationQuery } from "@/api/queries";
import type { NotificationTypeChoice } from "@/components/inbox/inbox-filters";
import type { InboxSort, Notification } from "@/components/inbox/model";
import { useInboxKeys } from "@/components/inbox/use-inbox-keys";
import { useKeptOpen } from "@/components/inbox/use-kept-open";
import { useListScroll } from "@/components/inbox/use-list-scroll";
import { useOpened } from "@/components/inbox/use-opened";
import { useRows } from "@/components/inbox/use-rows";
import { allowed, useAllowed } from "@/lib/access";
import { useNarrow } from "@/lib/narrow";

/** Opens an item, or none; `fromList`: from the list on a narrow window, whose Back returns to it. */
export type SelectItem = (id: number | undefined, fromList?: boolean) => void;

export interface InboxProps {
  /** The project whose notifications to show; every project's when omitted, each row then naming its own. */
  project?: string | undefined;
  /** The opened item's id. */
  selected: number | undefined;
  onSelect: SelectItem;
}

/** Each item's project as the viewer sees it: its name, their access to it, and whether they may act on the item. */
function useItemProjects(project: string | undefined) {
  // one project's needs no list of every project (which a public view's visitor may not read)
  const projects = useQuery({ ...projectsQuery, enabled: project === undefined }).data;
  const here = useAllowed();
  const find = (id: number | null | undefined) => projects?.find((known) => known.id === id);
  return {
    nameOf: (id: number | null | undefined) => find(id)?.name,
    accessOf: (each: Notification) => find(each.project_id)?.access,
    // across projects, an item about no project is the factory's, which only a factory admin sees
    writes: (each: Notification) =>
      project !== undefined
        ? here.write
        : each.project_id == null ||
          allowed({ access: find(each.project_id)?.access ?? "read", signedIn: true }).write,
  };
}

/** What the sidebar's controls choose. */
function useControls() {
  const [notificationType, setNotificationType] = useState<NotificationTypeChoice>("all");
  const [resolved, setResolved] = useState(false);
  const [sort, setSort] = useState<InboxSort>("priority");
  return { notificationType, setNotificationType, resolved, setResolved, sort, setSort };
}

/** The inbox's state (`Inbox` draws it): its controls, its rows, the opened item and what opens next. */
export function useInbox({ project, selected, onSelect }: InboxProps) {
  const controls = useControls();
  const [cursor, setCursor] = useState<number>();
  const narrow = useNarrow();
  const scope: NotificationQuery = useMemo(() => (project ? { project } : {}), [project]);
  const found = useRows(scope, controls.notificationType, controls.resolved, controls.sort);
  const { list, rows, order } = found;
  const stored = useQuery(notificationCountQuery({ ...scope, resolved: "false" })).data;
  const { nameOf, accessOf, writes } = useItemProjects(project);
  const visible = useMemo(
    () => new Set(rows.flatMap((row) => row.items.map((each) => each.id))),
    [rows],
  );
  const shown = useCallback((id: number) => visible.has(id), [visible]);
  const next = useCallback(
    (id: number) => {
      const at = rows.findIndex((row) => row.items.some((each) => each.id === id));
      // after the last one, the one before; on a narrow window the list shows instead
      return (rows[at + 1] ?? (narrow ? undefined : rows[at - 1]))?.items[0]?.id;
    },
    [rows, narrow],
  );
  const item = useOpened(found.listed, selected, onSelect, { project, writes, shown, next });
  const { hidden, resolved } = item;
  /** On a narrow window, the item that shows in the list's place. */
  const detail = narrow && !hidden ? selected : undefined;
  const noteScroll = useListScroll(detail);
  const open = (each: Notification) => {
    setCursor(each.id);
    if (narrow) noteScroll();
    item.open(each, narrow && detail === undefined);
  };
  useInboxKeys({ order, cursor, setCursor, open, press: item.press });
  const loaded = list.data !== undefined;
  useKeptOpen({ order, loaded, narrow, selected, hidden, resolved, shown, next, onSelect });
  return { controls, found, stored, item, detail, narrow, cursor, open, nameOf, accessOf };
}
