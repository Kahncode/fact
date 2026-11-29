import { getRouteApi, Link } from "@tanstack/react-router";

import { Inbox } from "@/components/inbox/inbox";
import { Page } from "@/components/page";
import { RecentRuns } from "@/components/recent-runs";

const route = getRouteApi("/");

// Placeholder until the Home widgets exist (M4c): the newest runs across projects. An item opened from a desktop
// notification that belongs to no project (`?item=<id>`) opens here, in the inbox of every project.
export function HomePage() {
  const { item } = route.useSearch();
  const navigate = route.useNavigate();
  return (
    <Page title="Home">
      {item !== undefined && (
        <section className="flex flex-col gap-3">
          <h2 className="text-xl">Inbox</h2>
          <Inbox
            selected={item}
            onSelect={(id) => {
              void navigate({ search: id === undefined ? {} : { item: id }, replace: true });
            }}
          />
        </section>
      )}
      <section className="flex flex-col gap-3">
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="text-xl">Recent runs</h2>
          <Link to="/runs" className="text-sm text-sage-ink hover:underline">
            All runs
          </Link>
        </div>
        <RecentRuns />
      </section>
    </Page>
  );
}
