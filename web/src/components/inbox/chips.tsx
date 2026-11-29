import { useQuery } from "@tanstack/react-query";

import { projectsQuery } from "@/api/queries";
import { PullRequestLink } from "@/components/links";
import type { Notification, RunDetail } from "@/components/inbox/model";

const CHIP =
  "inline-flex max-w-48 items-center truncate rounded-sm border bg-paper px-1.5 font-mono text-[11px] leading-5 text-ink-muted hover:border-sage hover:text-ink";

/** A row's links: its run's PRs and its repository (the PRs', else the project's home). The task is the group's. */
export function RowChips({ item, run }: { item: Notification; run: RunDetail | undefined }) {
  const projects = useQuery(projectsQuery);
  const prs = run?.prs ?? [];
  const home = projects.data?.find((project) => project.id === item.project_id)?.home_repo;
  const repo = prs[0]?.repo ?? home;
  return (
    <span className="flex flex-wrap items-center gap-2">
      {prs.map((pr) => (
        <PullRequestLink key={pr.url} pr={pr} withRepo={new Set(prs.map((p) => p.repo)).size > 1} />
      ))}
      {repo && (
        <a
          href={`https://github.com/${repo}`}
          target="_blank"
          rel="noreferrer"
          aria-label={`Repository ${repo}`}
          className={CHIP}
        >
          {repo}
        </a>
      )}
    </span>
  );
}
