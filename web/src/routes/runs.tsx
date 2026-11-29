import { Page } from "@/components/page";
import { RunsList } from "@/components/runs/runs-list";
import type { RunsSearch } from "@/lib/runs-search";

/** Runs at `/runs` (every project) and in a project's Runs tab; the filters and page live in the URL. */
export function RunsPage({
  project,
  search,
  onSearchChange,
}: {
  project?: string | undefined;
  search: RunsSearch;
  onSearchChange: (search: RunsSearch) => void;
}) {
  return (
    <Page title="Runs">
      <RunsList project={project} search={search} onSearchChange={onSearchChange} />
    </Page>
  );
}
