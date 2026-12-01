import { Link, type LinkProps } from "@tanstack/react-router";

import { RelativeTime } from "@/components/relative-time";
import { MergedLine } from "@/components/projects/merged-line";
import { mergedCount, type ProjectSummary } from "@/components/projects/summary";
import { MENU_ROW } from "@/components/ui/menu";
import { CARD } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

// A project's summary, one component for the user home's cards and the project switcher's rows
// (docs/spec/11-ui-and-notifications.md, Home and Pages and URLs): its name, what needs you, its runs going and next
// up, and its PRs merged in the last 7 days. The card is a link to the project and looks like one.

export function PausedChip() {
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
          · {activity.running} running · {activity.next_up} next
        </>
      )}
    </p>
  );
}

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

/** The user home's card: the whole card is the link to the project's home, with an arrow that moves on hover. */
export function ProjectCard({ summary }: { summary: ProjectSummary }) {
  return (
    <Link
      to="/projects/$project"
      params={{ project: summary.project.name }}
      className={cn(
        CARD,
        "group flex flex-col gap-2 px-4 py-3 transition-colors hover:border-sage focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
      )}
    >
      <span className="flex items-center gap-2">
        <Name summary={summary} className="text-lg" />
        <span
          aria-hidden="true"
          className="text-ink-muted transition-transform group-hover:translate-x-0.5 group-hover:text-sage-ink"
        >
          →
        </span>
      </span>
      <Load summary={summary} />
      <Merged summary={summary} />
    </Link>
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
