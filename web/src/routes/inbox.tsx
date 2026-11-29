import { getRouteApi } from "@tanstack/react-router";

import { Inbox } from "@/components/inbox/inbox";
import { Page } from "@/components/page";

const route = getRouteApi("/$project/inbox");

/** A project's Inbox tab. */
export function InboxPage() {
  const { project } = route.useParams();
  const { item } = route.useSearch();
  const navigate = route.useNavigate();
  return (
    <Page title="Inbox">
      <Inbox
        project={project}
        selected={item}
        onSelect={(id) => {
          void navigate({
            search: id === undefined ? {} : { item: id },
            replace: true,
            resetScroll: false,
          });
        }}
      />
    </Page>
  );
}
