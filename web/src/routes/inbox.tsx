import { getRouteApi } from "@tanstack/react-router";

import { Inbox } from "@/components/inbox/inbox";
import { Page } from "@/components/page";

const projectRoute = getRouteApi("/$project/inbox");
const personalRoute = getRouteApi("/inbox");

/** Opening an item puts it in the URL (`?item=<id>`), without a history entry. */
function useSelect(navigate: ReturnType<typeof personalRoute.useNavigate>) {
  return (id: number | undefined) => {
    void navigate({
      search: id === undefined ? {} : { item: id },
      replace: true,
      resetScroll: false,
    });
  };
}

/** A project's Inbox tab. */
export function InboxPage() {
  const { project } = projectRoute.useParams();
  const { item } = projectRoute.useSearch();
  const select = useSelect(projectRoute.useNavigate());
  return (
    <Page title="Inbox">
      <Inbox project={project} selected={item} onSelect={select} />
    </Page>
  );
}

/** Your inbox at `/inbox`: every project's, and the items of no project (a desktop notification opens those here). */
export function PersonalInboxPage() {
  const { item } = personalRoute.useSearch();
  const select = useSelect(personalRoute.useNavigate());
  return (
    <Page title="Inbox">
      <Inbox selected={item} onSelect={select} />
    </Page>
  );
}
