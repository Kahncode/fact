import { Link } from "@tanstack/react-router";

import { CodeSpans } from "@/components/code-spans";
import { othersOf, type ProblemRow } from "@/components/inbox/model";
import { NARROW_LIST, NarrowRowBody } from "@/components/inbox/narrow-row";
import { AskLine, IconTile } from "@/components/inbox/notification-type-icon";
import { RelativeTime } from "@/components/relative-time";
import { Tag } from "@/components/ui/chip";
import { useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// A project with a problem to fix is one row of Home (docs/spec/ui-home.md, Home's Inbox): its most severe problem and
// how many more it has. It opens the project, whose banner says all of it and holds the action. The API decides which
// projects have one (`GET /problems-to-fix`).

export const PROJECT_PROBLEM = "Project problem";

/** The problem's icon, tinted by its severity. */
export function ProblemTile({ problem }: { problem: ProblemRow }) {
  return (
    <IconTile
      icon="error"
      tone={
        problem.severity === "error"
          ? "bg-status-failed/10 text-status-failed"
          : "bg-status-waiting/15 text-status-waiting"
      }
      label={PROJECT_PROBLEM}
    />
  );
}

/** Home's Inbox's rows of the projects with a problem to fix. */
export function ProblemRows({ problems }: { problems: readonly ProblemRow[] }) {
  const narrow = useNarrow();
  if (problems.length === 0) return null;
  return (
    <ul aria-label="Project problems" className={cn("flex flex-col gap-0.5", NARROW_LIST)}>
      {problems.map((problem) => (
        <li key={problem.project}>
          <Link
            to="/projects/$project"
            params={{ project: problem.project }}
            className="flex w-full min-w-0 items-start gap-3 rounded-md px-3 py-2 text-left transition-colors hover:bg-paper-sunken/60 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            <ProblemTile problem={problem} />
            {narrow ? (
              <NarrowRowBody
                title={<CodeSpans text={problem.headline} />}
                ask={othersOf(problem)}
                label={PROJECT_PROBLEM}
                project={problem.project}
                at={problem.since}
                unread
              />
            ) : (
              <>
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate text-sm font-semibold text-ink">
                    <CodeSpans text={problem.headline} />
                  </span>
                  <AskLine label={PROJECT_PROBLEM} ask={othersOf(problem)} />
                  <span className="mt-1 flex">
                    <Tag muted>{problem.project}</Tag>
                  </span>
                </span>
                <span className="shrink-0 text-xs whitespace-nowrap text-muted-foreground">
                  <RelativeTime value={problem.since} />
                </span>
              </>
            )}
          </Link>
        </li>
      ))}
    </ul>
  );
}
