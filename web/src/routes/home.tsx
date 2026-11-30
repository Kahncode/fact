import { getRouteApi } from "@tanstack/react-router";

import { ProjectHomeView, UserHomeView } from "@/components/home/home";
import { Inbox } from "@/components/inbox/inbox";
import { Page } from "@/components/page";

const route = getRouteApi("/");

// Home at `/`, across projects (docs/spec/11-ui-and-notifications.md, Home). An item opened from its Needs you list
// or from a desktop notification that belongs to no project (`?item=<id>`) opens here, in the inbox of every project.
export function HomePage() {
  const { item } = route.useSearch();
  const navigate = route.useNavigate();
  return (
    <Page title="Home">
      {item === undefined ? (
        <UserHomeView />
      ) : (
        <section className="flex flex-col gap-3">
          <h2 className="text-xl">Inbox</h2>
          <Inbox
            selected={item}
            onSelect={(id) => {
              void navigate({
                search: id === undefined ? {} : { item: id },
                replace: true,
                resetScroll: false,
              });
            }}
          />
        </section>
      )}
    </Page>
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
