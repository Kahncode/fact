import { getRouteApi } from "@tanstack/react-router";

import { Inbox } from "@/components/inbox/inbox";
import { Page } from "@/components/page";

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
    <Page title="Inbox">
      <Inbox project={project} selected={item} onSelect={select} controls="sidebar" />
    </Page>
  );
}
