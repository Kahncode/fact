import { Link } from "@tanstack/react-router";

import { Page } from "@/components/page";
import { RecentRuns } from "@/components/recent-runs";

// Placeholder until the Home widgets exist (M4c): the newest runs across projects.
export function HomePage() {
  return (
    <Page title="Home">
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
