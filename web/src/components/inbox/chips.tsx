import { useQuery } from "@tanstack/react-query";

import { projectsQuery } from "@/api/queries";
import {
  issueOf,
  pullRequestsOf,
  type Notification,
  type RunDetail,
} from "@/components/inbox/model";

const CHIP =
  "inline-flex max-w-48 items-center truncate rounded-sm border bg-paper px-1.5 font-mono text-[11px] leading-5 text-ink-muted hover:border-sage hover:text-ink";

function Chip({ href, label, children }: { href: string; label: string; children: string }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      aria-label={label}
      className={CHIP}
      onClick={(event) => {
        event.stopPropagation(); // a chip opens its link, not the row
      }}
    >
      {children}
    </a>
  );
}

/** A row's links: its run's PRs, its issue and its repository (the PRs', else the issue's, else the project's). */
export function RowChips({ item, run }: { item: Notification; run: RunDetail | undefined }) {
  const projects = useQuery(projectsQuery);
  const prs = pullRequestsOf(run);
  const issue = issueOf(run?.task_key);
  const home = projects.data?.find((project) => project.id === item.project_id)?.home_repo;
  const repo = prs[0]?.repo ?? issue?.repo ?? home;
  return (
    <span className="flex flex-wrap gap-1">
      {prs.map((pr) => (
        <Chip key={pr.url} href={pr.url} label={`PR ${pr.repo}#${String(pr.number)}`}>
          {`PR #${String(pr.number)}`}
        </Chip>
      ))}
      {issue && (
        <Chip href={issue.url} label={`Issue ${issue.repo}#${String(issue.number)}`}>
          {`#${String(issue.number)}`}
        </Chip>
      )}
      {repo && (
        <Chip href={`https://github.com/${repo}`} label={`Repository ${repo}`}>
          {repo}
        </Chip>
      )}
    </span>
  );
}
