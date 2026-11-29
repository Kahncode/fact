import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { projectsQuery } from "@/api/queries";
import { useStartAnyRun } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import type { Notification, RunDetail } from "@/components/inbox/model";
import { Button } from "@/components/ui/button";
import { homeBranch } from "@/lib/github";

// The "needs you" box of an opened inbox item: its kind's primary action. Nothing here dismisses the item: it leaves
// the inbox by itself once what it asks for is done (docs/spec/11-ui-and-notifications.md, Inbox).

const DANGER = "bg-status-failed text-white hover:bg-status-failed/90";

interface Props {
  item: Notification;
  run: RunDetail | undefined;
  project: string | undefined;
}

function Box({ children, note }: { children: ReactNode; note?: string }) {
  return (
    <section
      aria-label="Needs you"
      className="flex flex-col gap-2 rounded-md border border-status-waiting/50 bg-status-waiting/10 p-3"
    >
      <div className="flex flex-wrap gap-2">{children}</div>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </section>
  );
}

function RunLink({
  project,
  runId,
  step,
  children,
  primary = false,
  danger = false,
}: {
  project: string | undefined;
  runId: string | null | undefined;
  step?: string | undefined;
  children: ReactNode;
  primary?: boolean;
  danger?: boolean;
}) {
  if (!project || !runId) return null;
  return (
    <Button
      size="sm"
      variant={primary ? "default" : "outline"}
      asChild
      className={danger ? DANGER : undefined}
    >
      <Link to="/$project/runs/$runId" params={{ project, runId }} search={step ? { step } : {}}>
        {children}
      </Link>
    </Button>
  );
}

/** Run now on the run's task: it releases a hold, and its run's page opens. */
function RunNow({
  project,
  run,
  children,
}: {
  project: string | undefined;
  run: RunDetail | undefined;
  children: ReactNode;
}) {
  const start = useStartAnyRun();
  const navigate = useNavigate();
  if (!project || !run) return null;
  return (
    <>
      <Button
        size="sm"
        variant="outline"
        disabled={start.isPending}
        onClick={() => {
          start.mutate(
            { project, taskKey: run.task_key },
            {
              onSuccess: (started) =>
                void navigate({
                  to: "/$project/runs/$runId",
                  params: { project, runId: started.run_id },
                }),
            },
          );
        }}
      >
        {children}
      </Button>
      {start.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          {start.error.message}
        </p>
      )}
    </>
  );
}

/** The attempt the run failed at: its last finished step that did not pass. */
function failedStep(run: RunDetail | undefined): string | undefined {
  return run?.steps.findLast((step) => step.status === "finished" && step.outcome !== "passed")?.id;
}

/** What an `error` asks to fix: its link, else the project's `.fact/` on its home's default branch. */
function useFixLink(item: Notification): string | undefined {
  const projects = useQuery(projectsQuery);
  if (item.link) return item.link;
  const project = projects.data?.find((known) => known.id === item.project_id);
  return project && `https://github.com/${project.home_repo}/tree/${homeBranch(project)}/.fact`;
}

function ErrorFix({ item }: { item: Notification }) {
  const link = useFixLink(item);
  return (
    <Box note="Leaves the inbox by itself once fixed.">
      {link && (
        <Button size="sm" asChild className={DANGER}>
          <a href={link} target="_blank" rel="noreferrer">
            Open what to fix
            <Icon name="external" />
          </a>
        </Button>
      )}
    </Box>
  );
}

/** The kind's call to action; a gate's is its reply box (`Gate`, in the pane), so it has none here. */
export function NeedsYou({ item, run, project }: Props) {
  switch (item.kind) {
    case "prs_ready":
      return (
        <Box>
          {(run?.prs ?? []).map((pr) => (
            <Button key={pr.url} size="sm" asChild>
              <a href={pr.url} target="_blank" rel="noreferrer">
                <Icon name="pr" />
                Review PR #{pr.number}
              </a>
            </Button>
          ))}
          <RunLink project={project} runId={item.run_id}>
            Open the run
          </RunLink>
        </Box>
      );
    case "run_failed":
      return (
        <Box>
          <RunLink project={project} runId={item.run_id} step={failedStep(run)} primary danger>
            <Icon name="failed" />
            Open the failed step
          </RunLink>
          <RunNow project={project} run={run}>
            Run again
          </RunNow>
        </Box>
      );
    case "task_held":
      return (
        <Box note="Run now releases the hold.">
          <RunNow project={project} run={run}>
            Release and run now
          </RunNow>
          <RunLink project={project} runId={item.run_id}>
            Open the last run
          </RunLink>
        </Box>
      );
    case "error":
      return <ErrorFix item={item} />;
    case "usage_wait":
      return (
        <Box note="It resumes by itself at the time above.">
          <RunLink project={project} runId={item.run_id} primary>
            Open the run
          </RunLink>
        </Box>
      );
    default:
      return null;
  }
}
