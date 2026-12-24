import { getRouteApi } from "@tanstack/react-router";

import { Inbox } from "@/components/inbox/inbox";
import type { SelectItem } from "@/components/inbox/use-inbox";
import { PAGE_CLASSES } from "@/lib/page";
import { cn } from "@/lib/utils";

const projectRoute = getRouteApi("/projects/$project/inbox");
const homeRoute = getRouteApi("/inbox");

const MAIN = cn("flex flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES.wide);

/**
 * Opening an item puts it in the URL (`?item=<id>`), without a history entry; but on a narrow window an item opened
 * from the list (`fromList`) gets one, so the phone's Back returns to the list, which the entry's state says. An item
 * that takes another's place keeps that state.
 */
function selection(id: number | undefined, fromList: boolean) {
  return {
    search: id === undefined ? {} : { item: id },
    replace: !fromList,
    state: fromList ? { listBehind: true } : id === undefined ? {} : (true as const),
    resetScroll: false,
  };
}

/** A project's Inbox tab. */
export function InboxPage() {
  const { project } = projectRoute.useParams();
  const { item } = projectRoute.useSearch();
  const navigate = projectRoute.useNavigate();
  const select: SelectItem = (id, fromList = false) => void navigate(selection(id, fromList));
  return (
    <main className={MAIN}>
      <Inbox project={project} selected={item} onSelect={select} />
    </main>
  );
}

/** Home's Inbox tab: every project's. */
export function HomeInboxPage() {
  const { item } = homeRoute.useSearch();
  const navigate = homeRoute.useNavigate();
  const select: SelectItem = (id, fromList = false) => void navigate(selection(id, fromList));
  return (
    <main className={MAIN}>
      <Inbox selected={item} onSelect={select} />
    </main>
  );
}
