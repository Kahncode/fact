import { getRouteApi } from "@tanstack/react-router";

import { Inbox } from "@/components/inbox/inbox";
import { PageTitle } from "@/components/page";
import { PAGE_CLASSES } from "@/lib/page";
import { cn } from "@/lib/utils";

const projectRoute = getRouteApi("/projects/$project/inbox");

/** Opening an item puts it in the URL (`?item=<id>`), without a history entry. */
function useSelect(navigate: ReturnType<typeof projectRoute.useNavigate>) {
  return (id: number | undefined) => {
    void navigate({
      search: id === undefined ? {} : { item: id },
      replace: true,
      resetScroll: false,
    });
  };
}

/** A project's Inbox tab: the inbox with its controls in the left sidebar. */
export function InboxPage() {
  const { project } = projectRoute.useParams();
  const { item } = projectRoute.useSearch();
  const select = useSelect(projectRoute.useNavigate());
  return (
    <main className={cn("flex flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES.wide)}>
      <Inbox
        project={project}
        selected={item}
        onSelect={select}
        controls="sidebar"
        title={<PageTitle title="Inbox" />}
      />
    </main>
  );
}
