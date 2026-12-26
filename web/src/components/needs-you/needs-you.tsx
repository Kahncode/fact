import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { projectQuery, runQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { LinkifiedText } from "@/components/linkified-text";
import { reviewReasons } from "@/components/inbox/model";
import { NeedsYouCard } from "@/components/needs-you/card";
import { ChatOpenCard } from "@/components/needs-you/chat-open";
import { GateCard, OwnGate } from "@/components/needs-you/gate";
import type { GateControls } from "@/components/needs-you/gate-fields";
import { HeldCard } from "@/components/needs-you/held";
import { NeedContext, PROBLEM_TYPES, type Need } from "@/components/needs-you/need";
import { ProblemCard } from "@/components/needs-you/problem";
import { RefusalCard } from "@/components/needs-you/refusal";
import { Button } from "@/components/ui/button";
import { homeBranch } from "@/lib/github";
import { heldReason } from "@/lib/holds";
import { awaitedDeployments } from "@/lib/run-wait";

// The Needs you card (docs/spec/ui-inbox.md, Needs you card): what a task or run needs from a person and
// the actions that do it, one per notification type, the same in the inbox, on the task's page, on the run's page and
// in the step's panel. Nothing here dismisses anything: the need ends by itself once its action is done.

type RunDetail = Schemas["RunDetail"];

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
    <Button size="sm" variant={primary ? "default" : "secondary"} asChild>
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

/**
 * What an `error` sent before refusals had a class asks to fix: its link, else the project's `.fact/` on its home's
 * default branch. A refusal's card says whose problem it is (`RefusalCard`).
 */
function ErrorFix({ need, project }: { need: Need; project: string | undefined }) {
  const known = useQuery({ ...projectQuery(project ?? ""), enabled: Boolean(project) }).data;
  const link =
    need.link ?? (known && `https://github.com/${known.home_repo}/tree/${homeBranch(known)}/.fact`);
  return (
    <NeedsYouCard reason="Fix what the error says. It clears by itself once fixed.">
      {link && (
        <Button size="sm" variant="destructive" asChild>
          <a href={link} target="_blank" rel="noreferrer">
            Open what to fix
            <Icon name="external" />
          </a>
        </Button>
      )}
    </NeedsYouCard>
  );
}

/** A review's reasons, or nothing. */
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

function Gate({ need, project, gate }: Pick<NeedsYouProps, "need" | "project" | "gate">) {
  const question = need.body.trim();
  if (gate)
    return (
      <GateCard
        question={question}
        need={need.human_need}
        options={need.options ?? undefined}
        details={need}
        project={project}
        runId={need.run_id}
        gateId={need.gate_id}
        controls={gate}
      />
    );
  return need.run_id && need.gate_id ? (
    <OwnGate
      project={project}
      runId={need.run_id}
      gateId={need.gate_id}
      question={question}
      need={need.human_need}
      options={need.options ?? undefined}
      details={need}
    />
  ) : null;
}

/** The card of a review a run waits for: its PRs to review. A failed run only informs: no card. */
function ReviewCard({ need, project, run, here }: NeedsYouProps & { project: string }) {
  const runId = need.run_id ?? "";
  return (
    <NeedsYouCard
      reason="The pull request waits for your review."
      body={reasonsList(need.body)}
      more={
        runId !== here && (
          <RunLink project={project} runId={runId}>
            <Icon name="runs" />
            Open the run
          </RunLink>
        )
      }
    >
      {(run?.prs ?? []).map((pr) => (
        <Button key={pr.url} size="sm" asChild>
          <a href={pr.url} target="_blank" rel="noreferrer">
            <Icon name="pr" />
            Review PR #{pr.number}
          </a>
        </Button>
      ))}
    </NeedsYouCard>
  );
}

/**
 * The card of an approved PR held for a deployment approval: where to give it, from the run's review wait, else the
 * notification's link.
 */
function DeploymentCard({ need, project, run, here }: NeedsYouProps & { project: string }) {
  const runId = need.run_id ?? "";
  const jobs = run ? awaitedDeployments(run) : [];
  const links = new Map(jobs.map((job) => [job.url, `Approve ${job.environment}`]));
  if (links.size === 0 && need.link) links.set(need.link, "Review deployments");
  return (
    <NeedsYouCard
      reason="The approved pull request waits for a deployment approval."
      more={
        runId !== here && (
          <RunLink project={project} runId={runId}>
            <Icon name="runs" />
            Open the run
          </RunLink>
        )
      }
    >
      {[...links].map(([url, label]) => (
        <Button key={url} size="sm" asChild>
          <a href={url} target="_blank" rel="noreferrer">
            {label}
            <Icon name="external" />
          </a>
        </Button>
      ))}
    </NeedsYouCard>
  );
}

export function NeedsYou(props: NeedsYouProps) {
  return (
    <NeedContext.Provider value={props.need}>
      <NeedCard {...props} />
    </NeedContext.Provider>
  );
}

function NeedCard(props: NeedsYouProps) {
  const { need, project, here, gate } = props;
  const fetched = useQuery({
    ...runQuery(need.run_id ?? ""),
    enabled: Boolean(need.run_id) && props.run?.id !== need.run_id,
  });
  const run = props.run?.id === need.run_id ? props.run : fetched.data;
  if (need.notification_type === "error") {
    return need.refusal ? (
      <RefusalCard
        refusal={need.refusal}
        refusalKey={need.dedupe_key}
        error={need.body}
        project={project}
      />
    ) : (
      <ErrorFix need={need} project={project} />
    );
  }
  if (need.notification_type === "gate_waiting")
    return <Gate need={need} project={project} gate={gate} />;
  if (!project) return null;
  if (PROBLEM_TYPES.has(need.notification_type))
    return <ProblemCard need={need} project={project} />;
  if (need.notification_type === "task_held") {
    const taskKey = need.task_key ?? run?.task_key;
    return taskKey ? (
      <HeldCard
        project={project}
        taskKey={taskKey}
        runId={need.run_id}
        reason={heldReason(need.title)}
        body={need.body}
        showRun={need.run_id !== here}
        handoffRef={need.run_id === here ? undefined : run?.handoff_ref}
        run={run}
      />
    ) : null;
  }
  if (need.notification_type === "chat_open") {
    const taskKey = need.task_key ?? run?.task_key;
    return taskKey ? <ChatOpenCard project={project} taskKey={taskKey} /> : null;
  }
  if (need.notification_type === "deployment_approval" && need.run_id) {
    return <DeploymentCard {...props} project={project} run={run} />;
  }
  return need.notification_type === "prs_ready" && need.run_id ? (
    <ReviewCard {...props} project={project} run={run} />
  ) : null;
}
