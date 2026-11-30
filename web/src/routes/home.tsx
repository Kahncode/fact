import { getRouteApi } from "@tanstack/react-router";

import { ProjectHomeView } from "@/components/home/home";
import { UserHome } from "@/components/home/user-home";
import { Page } from "@/components/page";

const route = getRouteApi("/");

// The user home at `/` (docs/spec/11-ui-and-notifications.md, Home): its search holds the opened item (`?item=`) and
// the project the inbox is filtered to (`?project=`).
export function HomePage() {
  const search = route.useSearch();
  const navigate = route.useNavigate();
  return (
    <UserHome
      search={search}
      onSearch={(next) => {
        void navigate({ search: next, replace: true, resetScroll: false });
      }}
    />
  );
}

/** A project's Home, its default page. */
export function ProjectHomePage({ project }: { project: string }) {
  return (
    <Page title="Home">
      <ProjectHomeView project={project} />
    </Page>
  );
}
