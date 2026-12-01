import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { projectsQuery, runQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { LinkifiedText } from "@/components/linkified-text";
import { reviewReasons } from "@/components/inbox/model";
import { NeedsYouCard } from "@/components/needs-you/card";
import { GateCard, OwnGate, type GateControls } from "@/components/needs-you/gate";
import { HeldCard } from "@/components/needs-you/held";
import { NeedKind, questionOf, type Need } from "@/components/needs-you/need";
import { Button } from "@/components/ui/button";
import { homeBranch } from "@/lib/github";
import { heldReason } from "@/lib/holds";

// The Needs you card (docs/spec/11-ui-and-notifications.md, Needs you card): what a task or run needs from a person and
// the actions that do it, one per kind, the same in the inbox, on the task's page, on the run's page and in the step's
// panel. Nothing here dismisses anything: the need ends by itself once its action is done.

type RunDetail = Schemas["RunDetail"];

const DANGER = "bg-status-failed text-white hover:bg-status-failed/90";

export interface NeedsYouProps {
  need: Need;
  project: string | undefined;
  /** The need's run, when the page has it already. */
  run?: RunDetail | undefined;
  /** The run whose page this is: its links to that run are left out. */
  here?: string | undefined;
  /** The inbox answers a gate itself (its shortcuts); elsewhere the card does. */
  gate?: GateControls | undefined;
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
      <Link
        to="/projects/$project/runs/$runId"
        params={{ project, runId }}
        search={step ? { step } : {}}
      >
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
function ErrorFix({ need, project }: { need: Need; project: string | undefined }) {
  const projects = useQuery(projectsQuery);
  const known = projects.data?.find((each) => each.name === project);
  const link =
    need.link ?? (known && `https://github.com/${known.home_repo}/tree/${homeBranch(known)}/.fact`);
  return (
    <NeedsYouCard reason="fix what it says; it ends by itself once fixed.">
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

/** A review's reasons, or nothing, so a card without them keeps its buttons beside its line. */
function reasonsList(body: string): ReactNode {
  const reasons = reviewReasons(body);
  if (reasons.length === 0) return undefined;
  return (
    <ul aria-label="Why a review" className="list-disc pl-5">
      {reasons.map((why) => (
        <li key={why}>
          <LinkifiedText text={why} />
        </li>
      ))}
    </ul>
  );
}

function Gate({ need, gate }: { need: Need; gate: GateControls | undefined }) {
  const question = questionOf(need);
  if (gate) return <GateCard question={question} controls={gate} />;
  return need.run_id && need.gate_id ? (
    <OwnGate runId={need.run_id} gateId={need.gate_id} question={question} />
  ) : null;
}

/** The card of a need about one run: its PRs to review, its failed step, its usage wait. */
function RunCard({ need, project, run, here }: NeedsYouProps & { project: string }) {
  const runId = need.run_id ?? "";
  const away = runId !== here;
  switch (need.kind) {
    case "prs_ready":
      return (
        <NeedsYouCard
          reason="its pull request waits for your review."
          body={reasonsList(need.body)}
        >
          {(run?.prs ?? []).map((pr) => (
            <Button key={pr.url} size="sm" asChild>
              <a href={pr.url} target="_blank" rel="noreferrer">
                <Icon name="pr" />
                Review PR #{pr.number}
              </a>
            </Button>
          ))}
          {away && (
            <RunLink project={project} runId={runId}>
              Open the run
            </RunLink>
          )}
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
          {away && (
            <RunLink project={project} runId={runId} primary>
              Open the run
            </RunLink>
          )}
        </NeedsYouCard>
      );
    default:
      return null;
  }
}

export function NeedsYou(props: NeedsYouProps) {
  return (
    <NeedKind.Provider value={props.need.kind}>
      <NeedCard {...props} />
    </NeedKind.Provider>
  );
}

function NeedCard(props: NeedsYouProps) {
  const { need, project, here, gate } = props;
  const fetched = useQuery({
    ...runQuery(need.run_id ?? ""),
    enabled: Boolean(need.run_id) && props.run?.id !== need.run_id,
  });
  const run = props.run?.id === need.run_id ? props.run : fetched.data;
  if (need.kind === "error") return <ErrorFix need={need} project={project} />;
  if (need.kind === "gate_waiting") return <Gate need={need} gate={gate} />;
  if (!project) return null;
  if (need.kind === "task_held") {
    const taskKey = need.task_key ?? run?.task_key;
    return taskKey ? (
      <HeldCard
        project={project}
        taskKey={taskKey}
        runId={need.run_id}
        reason={heldReason(need.title)}
        showRun={need.run_id !== here}
      />
    ) : null;
  }
  return need.run_id ? <RunCard {...props} project={project} run={run} /> : null;
}
