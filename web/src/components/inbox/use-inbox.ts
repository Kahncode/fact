import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { placeOf } from "@/api/inbox-queries";
import { projectsQuery } from "@/api/queries";
import type { NotificationTypeChoice } from "@/components/inbox/inbox-filters";
import type { InboxSort, Notification } from "@/components/inbox/model";
import { useInboxKeys } from "@/components/inbox/use-inbox-keys";
import { useKeptOpen } from "@/components/inbox/use-kept-open";
import { useListScroll } from "@/components/inbox/use-list-scroll";
import { useNextRow } from "@/components/inbox/use-next-row";
import { useOpened } from "@/components/inbox/use-opened";
import { useRows } from "@/components/inbox/use-rows";
import { allowed, useAllowed } from "@/lib/access";
import { controlsWithout, type InboxControls } from "@/lib/inbox-search";
import { useNarrow } from "@/lib/narrow";

/** Opens an item, or none; `fromList`: from the list on a narrow window, whose Back returns to it. */
export type SelectItem = (id: number | undefined, fromList?: boolean) => void;

export interface InboxProps {
  /** The project whose notifications to show; every project's when omitted, each row then naming its own. */
  project?: string | undefined;
  /** What the list shows, from the address, and its setter. */
  controls: InboxControls;
  onControls: (change: (now: InboxControls) => InboxControls) => void;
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

/**
 * What the search field and the sidebar choose, each choice made on the address as it is then: a render may still show
 * the one before. The field shows what is typed (`text`) until the address has it.
 */
function useControls({ controls, onControls, selected }: InboxProps) {
  // the search typed with nothing open, until something is chosen: typing opens nothing
  const [typed, setTyped] = useState(false);
  const [draft, setDraft] = useState<string>();
  const inAddress = controls.q ?? "";
  if (draft === inAddress) setDraft(undefined);
  const choose = (name: keyof InboxControls, chosen: InboxControls) => {
    setTyped(false);
    onControls((now) => ({ ...controlsWithout(now, name), ...chosen }));
  };
  return {
    typed,
    setTyped,
    text: draft ?? inAddress,
    setText: (text: string) => {
      if (selected === undefined) setTyped(true);
      setDraft(text);
      onControls((now) => ({ ...controlsWithout(now, "q"), ...(text && { q: text }) }));
    },
    setFilter: (choice: NotificationTypeChoice) => {
      choose("filter", choice === "all" ? {} : { filter: choice });
    },
    setSort: (choice: InboxSort) => {
      choose("sort", choice === "newest" ? { sort: choice } : {});
    },
    setResolved: (on: boolean) => {
      choose("resolved", on ? { resolved: on } : {});
    },
    /** Clears the search and the filter. */
    clear: () => {
      setTyped(false);
      setDraft("");
      onControls((now) => controlsWithout(now, "q", "filter"));
    },
  };
}

/** The search field; `shown` on a narrow window once its button is pressed, or with a search in the address. */
function useSearchField({
  text,
  setText,
}: Pick<ReturnType<typeof useControls>, "text" | "setText">) {
  const [searching, setSearching] = useState(false);
  const shown = searching || text !== "";
  return {
    text,
    shown,
    type: (typed: string) => {
      setSearching(true); // emptied by hand, it stays
      setText(typed);
    },
    toggle: () => {
      setSearching(!shown);
      if (shown && text) setText("");
    },
  };
}

/** The inbox's state (`Inbox` draws it): its controls, its rows, the opened item and what opens next. */
export function useInbox(props: InboxProps) {
  const { project, controls, selected, onSelect } = props;
  const set = useControls(props);
  const search = useSearchField(set);
  const [cursor, setCursor] = useState<number>();
  const narrow = useNarrow();
  const found = useRows(project, controls);
  const { rows } = found;
  const { nameOf, accessOf, writes } = useItemProjects(project);
  const { step, openNext } = useNextRow({
    found,
    narrow,
    selected,
    onSelect,
    cursor,
    setCursor,
  });
  const item = useOpened(rows, selected, onSelect, { project, writes, controls, openNext });
  const { hidden, resolved } = item;
  /** On a narrow window, the item that shows in the list's place. */
  const detail = narrow && !hidden ? selected : undefined;
  const noteScroll = useListScroll(detail);
  const open = (id: number) => {
    setCursor(id);
    set.setTyped(false);
    if (narrow) noteScroll();
    item.open(id, narrow && detail === undefined);
  };
  const openCursor = () => {
    const row = rows[placeOf(rows, cursor)];
    if (row) open(row.item.id);
    return row !== undefined;
  };
  useInboxKeys({ step, openCursor, press: item.press });
  const { typed } = set;
  useKeptOpen({ found, controls, narrow, selected, hidden, resolved, typed, onSelect });
  return { set, search, found, item, detail, narrow, cursor, open, nameOf, accessOf };
}
