import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { reachableRepositoriesQuery } from "@/api/queries";
import { ErrorState, Loading } from "@/components/states";
import { GITHUB_APP_DOCS } from "@/lib/docs";
import { cn } from "@/lib/utils";

const SHOWN = 50; // repositories listed at once; the filter narrows the rest

/** Pick a new project's home among the repositories the GitHub App reaches; a home registered already is disabled. */
export function RepositoryPicker({
  selected,
  onSelect,
}: {
  selected: string | undefined;
  onSelect: (fullName: string) => void;
}) {
  const reachable = useQuery(reachableRepositoriesQuery);
  const [filter, setFilter] = useState("");
  if (reachable.isPending) {
    return <Loading label="Listing the repositories the GitHub App reaches…" />;
  }
  if (reachable.isError) {
    return (
      <ErrorState
        message="Could not list the repositories."
        onRetry={() => void reachable.refetch()}
      />
    );
  }
  const { repositories, install_url: installUrl, error } = reachable.data;
  if (error) {
    return (
      <div className="flex flex-col gap-2">
        <ErrorState message={error} />
        <a href={GITHUB_APP_DOCS} className="text-sm text-sage-ink hover:underline">
          How to set up the GitHub App
        </a>
      </div>
    );
  }
  const needle = filter.trim().toLowerCase();
  const matching = repositories.filter((repo) => repo.full_name.toLowerCase().includes(needle));
  return (
    <div className="flex flex-col gap-3">
      <input
        type="search"
        aria-label="Filter repositories"
        placeholder="Filter repositories"
        value={filter}
        onChange={(event) => {
          setFilter(event.target.value);
        }}
        className="h-9 rounded-md border bg-card px-3 text-sm"
      />
      <fieldset className="flex flex-col divide-y rounded-md border bg-card">
        <legend className="sr-only">Home repository</legend>
        {matching.length === 0 && (
          <p className="px-4 py-3 text-sm text-muted-foreground">No repository matches.</p>
        )}
        {matching.slice(0, SHOWN).map((repo) => (
          <label
            key={repo.full_name}
            className={cn(
              "flex items-center gap-3 px-4 py-2",
              repo.project ? "text-muted-foreground" : "cursor-pointer hover:bg-accent",
            )}
          >
            <input
              type="radio"
              name="home"
              value={repo.full_name}
              aria-label={repo.full_name}
              checked={selected === repo.full_name}
              disabled={Boolean(repo.project)}
              onChange={() => {
                onSelect(repo.full_name);
              }}
            />
            <code>{repo.full_name}</code>
            {repo.project && <span className="text-sm">home of {repo.project}</span>}
          </label>
        ))}
      </fieldset>
      {installUrl && (
        <p className="text-sm text-muted-foreground">
          Not listed?{" "}
          <a href={installUrl} className="text-sage-ink hover:underline">
            Install the GitHub App on it
          </a>
          .
        </p>
      )}
    </div>
  );
}
