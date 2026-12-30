import { Link, type LinkProps } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { RelativeTime } from "@/components/relative-time";
import { MergedLine } from "@/components/projects/merged-line";
import { mergedCount, type ProjectSummary } from "@/components/projects/summary";
import { MENU_ROW } from "@/components/ui/menu";
import { CARD } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

// A project's summary, one component for the user home's cards and the project switcher's rows
// (docs/spec/ui-home.md, Home): its name, what needs you, its runs going, those paused and next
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
          · {activity.running} running
          {activity.paused > 0 && ` · ${String(activity.paused)} paused`} · {activity.next_up} next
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

/** The user home's row of a project on a narrow window: its name over one line of numbers, the whole row its link. */
export function ProjectListRow({ summary }: { summary: ProjectSummary }) {
  const { project, needsYou, activity } = summary;
  return (
    <li>
      <Link
        to="/projects/$project"
        params={{ project: project.name }}
        className="flex min-h-11 items-center gap-2 px-3 py-2 hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
      >
        <span className="flex min-w-0 flex-1 flex-col">
          <Name summary={summary} />
          <span className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
            <span className={cn(needsYou > 0 && "font-semibold text-ink")}>
              {needsYou} need you
            </span>
            {activity && <span>{activity.running} running</span>}
            {activity && activity.paused > 0 && <span>{activity.paused} paused</span>}
            {activity && <span>{mergedCount(activity)} merged this week</span>}
          </span>
        </span>
        <Icon name="more" className="text-ink-muted" />
      </Link>
    </li>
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
