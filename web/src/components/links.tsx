import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import type { IconName } from "@/lib/icons";
import { MERGE_REVIEW_LABELS } from "@/lib/merge-review";
import { shortKey, trackerUrl } from "@/lib/task-key";
import { cn } from "@/lib/utils";
import { Tooltip } from "@/components/ui/tooltip";

// How the UI refers to a task and to a pull request, the same everywhere. A task's main link is fact's own page of it;
// beside it a small icon opens it in the task tracker (whatever the tracker, it is "the task tracker"). A PR reads as
// GitHub's issue list shows a linked one: a small icon colored by its state, and its number.

/** The external link to the task in its tracker, beside the task's key. */
export function TrackerIcon({ url, taskKey }: { url: string; taskKey: string }) {
  return (
    <Tooltip content="Open in the task tracker">
      <a
        href={url}
        target="_blank"
        rel="noreferrer"
        aria-label={`Open ${taskKey} in the task tracker`}
        className="inline-grid size-5 shrink-0 place-items-center rounded-md text-ink-muted hover:bg-accent hover:text-ink"
      >
        <Icon name="external" className="size-3.5" />
      </a>
    </Tooltip>
  );
}

/**
 * A task: its key linking to its page in fact (plain text while the project is unknown), and the tracker icon when it
 * has a page in its tracker (`url`, else the one its key names: an issue's). `row` makes the key the link a table row
 * follows; `short` shows only its id (`#12`); `label` shows the key as a text wrote it; `inline` sits in running text,
 * at its size.
 */
export function TaskLink({
  project,
  taskKey,
  url,
  row = false,
  short = false,
  label,
  inline = false,
  className,
}: {
  project: string | undefined;
  taskKey: string;
  url?: string | null | undefined;
  row?: boolean;
  short?: boolean;
  label?: string | undefined;
  inline?: boolean;
  className?: string;
}) {
  const text = label ?? (short ? shortKey(taskKey) : taskKey);
  const tracker = url ?? trackerUrl(taskKey);
  const size = inline ? "text-[0.95em]" : "truncate text-sm";
  return (
    <span className={cn("inline-flex max-w-full min-w-0 items-center gap-0.5", className)}>
      {project ? (
        <Link
          data-row-link={row || undefined}
          to="/projects/$project/tasks/$key"
          params={{ project, key: taskKey }}
          className={cn("font-mono text-sage-ink hover:underline", size)}
        >
          {text}
        </Link>
      ) : (
        <code className={size}>{text}</code>
      )}
      {tracker && <TrackerIcon url={tracker} taskKey={taskKey} />}
    </span>
  );
}

/**
 * A task page's own key, above its title: it opens the task where it comes from (its tracker), with the external icon;
 * a task with no origin (an internal task) shows its key as plain text.
 */
export function TaskOriginKey({
  taskKey,
  url,
}: {
  taskKey: string;
  url?: string | null | undefined;
}) {
  const origin = url ?? trackerUrl(taskKey);
  if (!origin) return <code className="truncate text-sm text-ink-muted">{taskKey}</code>;
  return (
    <a
      href={origin}
      target="_blank"
      rel="noreferrer"
      aria-label={`Open ${taskKey} in the task tracker`}
      className="inline-flex max-w-full min-w-0 items-center gap-1 font-mono text-sm text-sage-ink hover:underline"
    >
      <span className="truncate">{taskKey}</span>
      <Icon name="external" className="size-3.5 shrink-0" />
    </a>
  );
}

type PR = Schemas["RunPR"];

const PR_LOOKS = {
  open: { icon: "pr", tone: "text-pr-open", word: "open" },
  merged: { icon: "pr", tone: "text-pr-merged", word: "merged" },
  closed: { icon: "pr", tone: "text-pr-closed", word: "closed" },
} as const satisfies Record<
  Schemas["ChangeSetState"],
  { icon: IconName; tone: string; word: string }
>;

/** One PR: its state's icon and its number (with its repository's name when the run has PRs in several). */
export function PullRequestLink({ pr, withRepo = false }: { pr: PR; withRepo?: boolean }) {
  const look = PR_LOOKS[pr.state ?? "open"];
  const title = [
    `${pr.repo}#${String(pr.number)}`,
    pr.state && look.word,
    pr.merge_review && MERGE_REVIEW_LABELS[pr.merge_review],
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <a
      href={pr.url}
      target="_blank"
      rel="noreferrer"
      title={title}
      aria-label={`Pull request ${title}`}
      className="inline-flex items-center gap-1 rounded-md text-sm text-ink-muted hover:text-ink hover:underline"
    >
      <Icon name={look.icon} className={look.tone} />
      <span className="font-mono">
        {withRepo && pr.repo.split("/").pop()}#{pr.number}
      </span>
    </a>
  );
}

/** The run's PRs, or a dash. */
export function PullRequestLinks({ prs = [] }: { prs?: readonly PR[] | undefined }) {
  if (prs.length === 0) return <span className="text-muted-foreground">—</span>;
  const repos = new Set(prs.map((pr) => pr.repo));
  return (
    <ul aria-label="Pull requests" className="flex flex-wrap gap-x-2 gap-y-1">
      {prs.map((pr) => (
        <li key={pr.url}>
          <PullRequestLink pr={pr} withRepo={repos.size > 1} />
        </li>
      ))}
    </ul>
  );
}
