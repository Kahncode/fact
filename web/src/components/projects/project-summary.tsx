import { Link, type LinkProps } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { CompactNumber } from "@/components/compact-number";
import { RelativeTime } from "@/components/relative-time";
import { MergedLine } from "@/components/projects/merged-line";
import {
  mergedCount,
  PROJECT_STATE_STATUS,
  projectLink,
  projectState,
  type ProjectSummary,
} from "@/components/projects/summary";
import { MENU_ROW } from "@/components/ui/menu";
import { StatusDot } from "@/components/ui/status-dot";
import { CARD } from "@/components/ui/surface";
import { FOCUSED_ROW } from "@/lib/row-keys";
import { cn } from "@/lib/utils";

// A project's summary (docs/spec/ui-home.md, What a project shows): one content for the user home's cards and the rows
// of Home and Projects on a narrow window, and a compact one for the project switcher's rows. An onboarding project
// shows its home repository in place of its numbers.

function PausedChip() {
  return (
    <span className="rounded-md border border-status-waiting/50 px-1.5 text-xs text-status-waiting">
      paused
    </span>
  );
}

function Load({ summary }: { summary: ProjectSummary }) {
  const { needsYou, activity } = summary;
  return (
    <p className="text-sm text-ink-muted">
      <span className={cn("font-mono font-bold", needsYou > 0 ? "text-ink" : undefined)}>
        {needsYou}
      </span>{" "}
      <span className={needsYou > 0 ? "text-ink" : undefined}>need you</span>
      {activity && (
        <>
          {" "}
          · {activity.running} running
          {activity.paused > 0 && ` · ${String(activity.paused)} paused`} · {activity.next_up} next
        </>
      )}
    </p>
  );
}

/** The switcher's line of the merged PRs. */
function Merged({ summary }: { summary: ProjectSummary }) {
  const { activity } = summary;
  if (!activity) return null;
  const merged = mergedCount(activity);
  return (
    <p className="flex items-center gap-2 text-xs text-ink-muted">
      <MergedLine days={activity.merged_days} />
      <span>
        {merged} merged this week
        {activity.last_merged_at && (
          <>
            {" "}
            · last <RelativeTime value={activity.last_merged_at} />
          </>
        )}
      </span>
    </p>
  );
}

/** The merged PRs, when the last one merged, and the cost at the right. */
function Week({ summary }: { summary: ProjectSummary }) {
  const { activity } = summary;
  if (!activity) return null;
  return (
    <span className="flex flex-wrap items-center gap-x-2 text-xs text-ink-muted">
      <MergedLine days={activity.merged_days} />
      <span>
        {mergedCount(activity)} merged
        {activity.last_merged_at && (
          <>
            {" "}
            · <RelativeTime value={activity.last_merged_at} />
          </>
        )}
      </span>
      <span className="ml-auto font-mono tabular-nums">
        <CompactNumber
          value={activity.cost_usd}
          usd
          suffix={activity.cost_unknown_steps ? " +?" : ""}
          inLink
        />
      </span>
    </span>
  );
}

function Name({ summary, className }: { summary: ProjectSummary; className?: string }) {
  return (
    <span className="flex min-w-0 flex-1 items-center gap-2">
      <span className={cn("truncate font-heading font-semibold", className)}>
        {summary.project.name}
      </span>
      {summary.project.paused && <PausedChip />}
    </span>
  );
}

/** The three lines of a card and of a narrow row; `end` follows the state. */
function SummaryLines({
  summary,
  nameClass,
  end,
}: {
  summary: ProjectSummary;
  nameClass?: string;
  end?: ReactNode;
}) {
  const { project } = summary;
  const state = projectState(project);
  return (
    <>
      <span className="flex items-center gap-2">
        <span className={cn("min-w-0 flex-1 truncate font-heading font-semibold", nameClass)}>
          {project.name}
        </span>
        <span className="flex items-center gap-1.5 text-xs text-ink-muted">
          <StatusDot status={PROJECT_STATE_STATUS[state]} />
          {state}
        </span>
        {end}
      </span>
      {state === "Onboarding" ? (
        <code className="text-xs wrap-anywhere text-ink-muted">{project.home_repo}</code>
      ) : (
        <>
          <Load summary={summary} />
          <Week summary={summary} />
        </>
      )}
    </>
  );
}

/** The user home's card: the whole card is the link to the project, with an arrow that moves on hover. */
export function ProjectCard({ summary }: { summary: ProjectSummary }) {
  return (
    <Link
      {...projectLink(summary.project)}
      className={cn(
        CARD,
        "group flex flex-col gap-2 px-4 py-3 transition-colors hover:border-sage focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
      )}
    >
      <SummaryLines
        summary={summary}
        nameClass="text-lg"
        end={
          <span
            aria-hidden="true"
            className="text-ink-muted transition-transform group-hover:translate-x-0.5 group-hover:text-sage-ink"
          >
            →
          </span>
        }
      />
    </Link>
  );
}

/** The projects on a narrow window, on Home and on Projects: one list, each row its link as a whole. */
export function ProjectRows({ summaries }: { summaries: readonly ProjectSummary[] }) {
  return (
    <ul aria-label="Projects" className={cn(CARD, "divide-y")}>
      {summaries.map((summary) => (
        <li key={summary.project.id} className={FOCUSED_ROW}>
          <Link
            data-row-link
            {...projectLink(summary.project)}
            className="flex min-h-14 flex-col justify-center gap-1 p-3 hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            <SummaryLines summary={summary} />
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** The project switcher's row: the same summary, compact, linking where `link` says (the same tab of that project). */
export function ProjectMenuRow({
  summary,
  link,
  current,
  onPick,
}: {
  summary: ProjectSummary;
  link: LinkProps;
  current: boolean;
  onPick: () => void;
}) {
  return (
    <Link
      {...link}
      role="menuitem"
      aria-current={current ? "true" : undefined}
      onClick={onPick}
      className={cn(MENU_ROW, "flex-col items-start gap-1 aria-[current=true]:bg-sage-soft")}
    >
      <Name summary={summary} />
      <Load summary={summary} />
      <Merged summary={summary} />
    </Link>
  );
}
