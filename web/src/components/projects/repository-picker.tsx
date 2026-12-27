import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { reachableRepositoriesQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { ErrorState, Loading } from "@/components/states";
import { Radio } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { CARD } from "@/components/ui/surface";
import { GITHUB_APP_DOCS } from "@/lib/docs";
import { installUrlFrom, useHere } from "@/lib/github-install";
import { cn } from "@/lib/utils";

const SHOWN = 50; // repositories listed at once; the filter narrows the rest

/** Pick a new project's home among the repositories the GitHub App reaches; a home registered already is disabled and links to its project. */
export function RepositoryPicker({
  selected,
  onSelect,
}: {
  selected: string | undefined;
  onSelect: (fullName: string) => void;
}) {
  const reachable = useQuery(reachableRepositoriesQuery);
  const [filter, setFilter] = useState("");
  const here = useHere();
  if (reachable.isPending) {
    return <Loading label="Loading the repositories fact can reach on GitHub…" />;
  }
  if (reachable.isError) {
    return (
      <ErrorState
        message="Could not list the repositories"
        error={reachable.error}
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
  if (repositories.length === 0) {
    return (
      <p className={cn(CARD, "px-4 py-3 text-sm text-muted-foreground")}>
        The GitHub App reaches no repository you are an admin of yet.
        {installUrl && (
          <>
            {" "}
            <a href={installUrlFrom(installUrl, here)} className="text-sage-ink hover:underline">
              Install it on one
            </a>
            .
          </>
        )}
      </p>
    );
  }
  const needle = filter.trim().toLowerCase();
  const matching = repositories.filter((repo) => repo.full_name.toLowerCase().includes(needle));
  return (
    <div className="flex flex-col gap-3">
      <Input
        type="search"
        aria-label="Filter repositories"
        placeholder="Filter repositories"
        icon={<Icon name="search" />}
        value={filter}
        onChange={(event) => {
          setFilter(event.target.value);
        }}
      />
      <fieldset className={cn(CARD, "flex flex-col divide-y")}>
        <legend className="sr-only">Home repository</legend>
        {matching.length === 0 && (
          <p className="px-4 py-3 text-sm text-muted-foreground">
            No repository matches <q>{filter.trim()}</q>.
          </p>
        )}
        {matching.slice(0, SHOWN).map((repo) => (
          <Radio
            key={repo.full_name}
            name="home"
            value={repo.full_name}
            aria-label={repo.full_name}
            checked={selected === repo.full_name}
            disabled={Boolean(repo.project)}
            onChange={() => {
              onSelect(repo.full_name);
            }}
            className={cn(
              "flex gap-3 px-4 py-2",
              repo.project ? "cursor-default text-muted-foreground" : "hover:bg-accent",
            )}
          >
            <code>{repo.full_name}</code>
            {repo.project && (
              <span>
                home of{" "}
                <Link
                  to="/projects/$project"
                  params={{ project: repo.project }}
                  className="text-sage-ink hover:underline"
                >
                  {repo.project}
                </Link>
              </span>
            )}
          </Radio>
        ))}
      </fieldset>
      {installUrl && (
        <p className="text-sm text-muted-foreground">
          Not listed?{" "}
          <a href={installUrlFrom(installUrl, here)} className="text-sage-ink hover:underline">
            Install the GitHub App on it
          </a>
          .
        </p>
      )}
    </div>
  );
}
