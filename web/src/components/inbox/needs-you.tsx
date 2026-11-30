import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { projectsQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import type { Notification, RunDetail } from "@/components/inbox/model";
import { NeedsYouCard } from "@/components/needs-you/card";
import { HeldCard } from "@/components/needs-you/held";
import { Button } from "@/components/ui/button";
import { heldReason } from "@/lib/holds";
import { homeBranch } from "@/lib/github";

// The Needs you card of an opened inbox item: its kind's actions. Nothing here dismisses the item: it leaves the inbox
// by itself once what it asks for is done (docs/spec/11-ui-and-notifications.md, Inbox).

const DANGER = "bg-status-failed text-white hover:bg-status-failed/90";

interface Props {
  item: Notification;
  run: RunDetail | undefined;
  project: string | undefined;
}

function RunLink({
  project,
  runId,
  step,
  children,
  primary = false,
}: {
  project: string;
  runId: string;
  step?: string | undefined;
  children: ReactNode;
  primary?: boolean;
}) {
  return (
    <Button size="sm" variant={primary ? "default" : "outline"} asChild>
      <Link to="/$project/runs/$runId" params={{ project, runId }} search={step ? { step } : {}}>
        {children}
      </Link>
    </Button>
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
    <NeedsYouCard reason="fix what it says above; it leaves the inbox by itself once fixed.">
      {link && (
        <Button size="sm" asChild className={DANGER}>
          <a href={link} target="_blank" rel="noreferrer">
            Open what to fix
            <Icon name="external" />
          </a>
        </Button>
      )}
    </NeedsYouCard>
  );
}

/** The card of an item about a run: its PRs to review, its failed step, its usage wait. */
function RunCard({
  item,
  run,
  project,
  runId,
}: {
  item: Notification;
  run: RunDetail | undefined;
  project: string;
  runId: string;
}) {
  switch (item.kind) {
    case "prs_ready":
      return (
        <NeedsYouCard reason="its pull request waits for your review.">
          {(run?.prs ?? []).map((pr) => (
            <Button key={pr.url} size="sm" asChild>
              <a href={pr.url} target="_blank" rel="noreferrer">
                <Icon name="pr" />
                Review PR #{pr.number}
              </a>
            </Button>
          ))}
          <RunLink project={project} runId={runId}>
            Open the run
          </RunLink>
        </NeedsYouCard>
      );
    case "run_failed":
      return (
        <NeedsYouCard reason="its run failed.">
          <RunLink project={project} runId={runId} step={failedStep(run)} primary>
            <Icon name="failed" />
            Open the failed step
          </RunLink>
        </NeedsYouCard>
      );
    case "usage_wait":
      return (
        <NeedsYouCard reason="it resumes by itself once the usage limit resets.">
          <RunLink project={project} runId={runId} primary>
            Open the run
          </RunLink>
        </NeedsYouCard>
      );
    default:
      return null;
  }
}

/** The kind's card; a gate's is its reply box (`Gate`, in the pane), so it has none here. */
export function NeedsYou({ item, run, project }: Props) {
  if (item.kind === "error") return <ErrorFix item={item} />;
  if (!project) return null;
  if (item.kind === "task_held") {
    const taskKey = item.task_key ?? run?.task_key;
    return taskKey ? (
      <HeldCard
        project={project}
        taskKey={taskKey}
        runId={item.run_id}
        reason={heldReason(item.title)}
      />
    ) : null;
  }
  return item.run_id ? (
    <RunCard item={item} run={run} project={project} runId={item.run_id} />
  ) : null;
}
