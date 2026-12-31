import { getRouteApi } from "@tanstack/react-router";
import { useCallback, useMemo } from "react";

import { Inbox } from "@/components/inbox/inbox";
import type { SelectItem } from "@/components/inbox/use-inbox";
import type { InboxControls, InboxSearch } from "@/lib/inbox-search";
import { PAGE_CLASSES } from "@/lib/page";
import { cn } from "@/lib/utils";

const projectRoute = getRouteApi("/projects/$project/inbox");
const homeRoute = getRouteApi("/inbox");

const MAIN = cn("flex flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES.wide);

type ControlsChange = (now: InboxControls) => InboxControls;

/**
 * Opening an item puts it in the URL (`?item=<id>`), beside what the list shows, without a history entry; but on a
 * narrow window an item opened from the list (`fromList`) gets one, so the phone's Back returns to the list, which the
 * entry's state says. An item that takes another's place keeps that state.
 */
function selection(id: number | undefined, fromList: boolean) {
  return {
    search: (now: InboxSearch): InboxSearch => {
      const next = { ...now };
      delete next.item;
      return id === undefined ? next : { ...next, item: id };
    },
    replace: !fromList,
    state: fromList ? { listBehind: true } : id === undefined ? {} : (true as const),
    resetScroll: false,
  };
}

/** What the list shows, in the URL beside the opened item, without a history entry. */
function listing(change: ControlsChange) {
  return {
    search: ({ item, ...controls }: InboxSearch): InboxSearch => ({
      ...change(controls),
      ...(item && { item }),
    }),
    replace: true,
    state: true as const,
    resetScroll: false,
  };
}

/** The Inbox's part of the URL: the opened item, and what the list shows. */
function useInboxSearch({ item, q, filter, sort, resolved }: InboxSearch) {
  const controls: InboxControls = useMemo(
    () => ({
      ...(q && { q }),
      ...(filter && { filter }),
      ...(sort && { sort }),
      ...(resolved && { resolved }),
    }),
    [q, filter, sort, resolved],
  );
  return { selected: item, controls };
}

/** A project's Inbox tab. */
export function InboxPage() {
  const { project } = projectRoute.useParams();
  const shown = useInboxSearch(projectRoute.useSearch());
  const navigate = projectRoute.useNavigate();
  const select: SelectItem = useCallback(
    (id, fromList = false) => void navigate(selection(id, fromList)),
    [navigate],
  );
  const list = (change: ControlsChange) => void navigate(listing(change));
  return (
    <main className={MAIN}>
      {/* another project's Inbox starts afresh: no row of this one stands in for its own */}
      <Inbox key={project} project={project} {...shown} onSelect={select} onControls={list} />
    </main>
  );
}

/** Home's Inbox tab: every project's. */
export function HomeInboxPage() {
  const shown = useInboxSearch(homeRoute.useSearch());
  const navigate = homeRoute.useNavigate();
  const select: SelectItem = useCallback(
    (id, fromList = false) => void navigate(selection(id, fromList)),
    [navigate],
  );
  const list = (change: ControlsChange) => void navigate(listing(change));
  return (
    <main className={MAIN}>
      <Inbox {...shown} onSelect={select} onControls={list} />
    </main>
  );
}
